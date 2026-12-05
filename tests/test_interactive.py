import numpy as np
import pandas as pd
import pytest

from src.models import interactive


@pytest.fixture
def prices():
    rng = np.random.default_rng(42)
    n = 400
    close = 100 * (1 + rng.normal(0, 0.02, n)).cumprod()
    return pd.DataFrame(
        {
            "open": close * 0.999,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": rng.integers(100000, 500000, n),
        },
        index=pd.date_range("2023-01-01", periods=n, freq="B"),
    )


@pytest.fixture
def config(tmp_path):
    return {
        "features": {},
        "model": {"type": "logistic_regression", "model_path": str(tmp_path)},
        "data": {"raw_path": str(tmp_path)},
    }


def test_horizon_targets_purged_holdout_and_latest_features(monkeypatch, prices, config):
    fits = []
    tests = []

    class Model:
        def predict(self, X):
            tests.append(X.index)
            return np.ones(len(X))

        def predict_proba(self, X):
            if len(X) == 1:
                assert X.index[-1] == prices.index[-1]
            return np.tile([[0.4, 0.6]], (len(X), 1))

    class Trainer:
        def __init__(self, _config):
            self.model = Model()

        def train(self, X, y):
            fits.append((X.index, y.copy()))

    monkeypatch.setattr(interactive, "ModelTrainer", Trainer)
    result = interactive.forecast_history("TEST", prices, config)
    assert result["as_of"] == prices.index[-1].date().isoformat()
    assert [f["trading_days"] for f in result["forecasts"]] == [1, 5, 10, 21]
    for i, horizon in enumerate(interactive.HORIZONS):
        train_index, train_y = fits[2 * i]
        all_index, all_y = fits[2 * i + 1]
        expected = (prices.close.shift(-horizon) > prices.close).astype(int)
        pd.testing.assert_series_equal(all_y, expected.loc[all_index].rename("outcome"))
        assert prices.index.get_loc(train_index[-1]) + horizon < prices.index.get_loc(tests[i][0])
        assert all_index[-1] == prices.index[-horizon - 1]
        assert train_y.index.equals(train_index)


def test_forecast_runs_real_model(prices, config):
    result = interactive.forecast_history("TEST", prices, config)
    for forecast in result["forecasts"]:
        assert 0 <= forecast["prob_up"] <= 1
        assert 0 <= forecast["holdout_accuracy"] <= 1
        assert 0 <= forecast["holdout_precision"] <= 1
        assert 0 <= forecast["holdout_recall"] <= 1
        assert 0 <= forecast["holdout_f1"] <= 1
        assert 0 <= forecast["holdout_auc_roc"] <= 1
        assert forecast["holdout_samples"] > 0


def test_single_class_holdout_metrics_are_explicitly_undefined():
    actual = np.array([0, 0, 0])
    predicted = np.array([0, 0, 0])
    metrics = interactive.holdout_metrics(actual, predicted, np.array([0.1, 0.2, 0.3]))
    assert metrics == {
        "holdout_accuracy": 1.0,
        "holdout_precision": None,
        "holdout_recall": None,
        "holdout_f1": None,
        "holdout_auc_roc": None,
    }


def test_holdout_metrics_use_up_class_and_probabilities():
    actual = np.array([0, 0, 1, 1])
    predicted = np.array([0, 1, 0, 1])
    metrics = interactive.holdout_metrics(actual, predicted, np.array([0.1, 0.8, 0.4, 0.9]))
    assert metrics == {
        "holdout_accuracy": 0.5,
        "holdout_precision": 0.5,
        "holdout_recall": 0.5,
        "holdout_f1": 0.5,
        "holdout_auc_roc": 0.75,
    }


def test_insufficient_history_and_invalid_ticker(prices, config):
    with pytest.raises(ValueError, match="Not enough usable history"):
        interactive.forecast_history("TEST", prices.iloc[:100], config)
    with pytest.raises(ValueError, match="valid Yahoo Finance"):
        interactive.forecast_ticker("../BAD", config)
