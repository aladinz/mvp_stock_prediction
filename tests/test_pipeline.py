"""
Integration-style tests for ModelTrainer, Predictor, and Evaluator.

No network calls – all tests use synthetic in-memory data.
"""

import numpy as np
import pandas as pd
import pytest

from src.evaluation.evaluator import Evaluator
from src.models.predictor import Predictor
from src.models.trainer import ModelTrainer


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

FEATURE_COLS = [
    "return_1d",
    "return_5d",
    "price_ma10_ratio",
    "price_ma20_ratio",
    "rsi",
    "volatility_10d",
    "volatility_20d",
    "volume_change",
    "volume_ma_ratio",
    "high_low_range",
    "close_open_return",
    "day_of_week",
]


@pytest.fixture()
def trainer_config(tmp_path) -> dict:
    return {
        "type": "logistic_regression",
        "model_path": str(tmp_path / "models"),
        "train_start": "2023-01-01",
        "train_end": "2023-12-31",
        "test_start": "2024-01-01",
    }


def _make_features(n: int = 300, seed: int = 0) -> pd.DataFrame:
    """Return a synthetic labelled feature DataFrame."""
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2023-01-01", periods=n, freq="B")
    data = {
        "return_1d": rng.standard_normal(n) * 0.01,
        "return_5d": rng.standard_normal(n) * 0.02,
        "price_ma10_ratio": rng.standard_normal(n) * 0.01,
        "price_ma20_ratio": rng.standard_normal(n) * 0.01,
        "rsi": rng.uniform(20, 80, n),
        "volatility_10d": np.abs(rng.standard_normal(n)) * 0.01,
        "volatility_20d": np.abs(rng.standard_normal(n)) * 0.01,
        "volume_change": rng.standard_normal(n) * 0.05,
        "volume_ma_ratio": rng.uniform(0.5, 2.0, n),
        "high_low_range": rng.uniform(0.005, 0.03, n),
        "close_open_return": rng.standard_normal(n) * 0.005,
        "day_of_week": np.tile(range(5), n // 5 + 1)[:n],
        "target": rng.integers(0, 2, n),
    }
    df = pd.DataFrame(data, index=dates)
    df.index.name = "date"
    return df


@pytest.fixture()
def synthetic_features() -> pd.DataFrame:
    return _make_features()


# ---------------------------------------------------------------------------
# ModelTrainer tests
# ---------------------------------------------------------------------------


def test_trainer_trains_logistic_regression(trainer_config, synthetic_features):
    trainer = ModelTrainer(trainer_config)
    X = synthetic_features[FEATURE_COLS]
    y = synthetic_features["target"]
    trainer.train(X, y)
    assert trainer.model is not None


def test_trainer_predictions_are_binary(trainer_config, synthetic_features):
    trainer = ModelTrainer(trainer_config)
    X = synthetic_features[FEATURE_COLS]
    y = synthetic_features["target"]
    trainer.train(X, y)
    preds = trainer.model.predict(X)
    assert set(preds).issubset({0, 1})


def test_trainer_save_and_load(trainer_config, synthetic_features, tmp_path):
    trainer = ModelTrainer(trainer_config)
    X = synthetic_features[FEATURE_COLS]
    y = synthetic_features["target"]
    trainer.train(X, y)
    trainer.save("test_model.pkl")

    # Load into a fresh trainer
    trainer2 = ModelTrainer(trainer_config)
    trainer2.load("test_model.pkl")
    assert trainer2.model is not None
    preds = trainer2.model.predict(X)
    assert len(preds) == len(X)


def test_build_training_dataset_shape(trainer_config, synthetic_features):
    trainer = ModelTrainer(trainer_config)
    ticker_features = {
        "AAPL": synthetic_features,
        "MSFT": synthetic_features.copy(),
    }
    X, y = trainer.build_training_dataset(
        ticker_features, FEATURE_COLS, "2023-01-01", "2023-12-31"
    )
    assert len(X) > 0
    assert len(X) == len(y)
    assert list(X.columns) == FEATURE_COLS


def test_build_training_dataset_raises_on_empty(trainer_config):
    trainer = ModelTrainer(trainer_config)
    with pytest.raises(ValueError):
        trainer.build_training_dataset({}, FEATURE_COLS, "2023-01-01", "2023-12-31")


# ---------------------------------------------------------------------------
# Predictor tests
# ---------------------------------------------------------------------------


def test_predictor_output_columns(trainer_config, synthetic_features, tmp_path):
    trainer = ModelTrainer(trainer_config)
    trainer.train(synthetic_features[FEATURE_COLS], synthetic_features["target"])

    predictor = Predictor(trainer.model, FEATURE_COLS, str(tmp_path / "predictions"))
    preds = predictor.predict_latest({"AAPL": synthetic_features})

    assert set(preds.columns) == {"date", "ticker", "prob_up", "direction", "confidence"}
    assert len(preds) == 1
    assert preds.iloc[0]["direction"] in ("up", "down")


def test_predictor_confidence_range(trainer_config, synthetic_features, tmp_path):
    trainer = ModelTrainer(trainer_config)
    trainer.train(synthetic_features[FEATURE_COLS], synthetic_features["target"])

    predictor = Predictor(trainer.model, FEATURE_COLS, str(tmp_path / "predictions"))
    preds = predictor.predict_latest({"AAPL": synthetic_features})

    assert preds["confidence"].between(0.0, 1.0).all()


# ---------------------------------------------------------------------------
# Evaluator tests
# ---------------------------------------------------------------------------


def test_evaluator_returns_expected_keys(trainer_config, synthetic_features):
    trainer = ModelTrainer(trainer_config)
    trainer.train(synthetic_features[FEATURE_COLS], synthetic_features["target"])

    evaluator = Evaluator(trainer.model, FEATURE_COLS)
    # Use a portion of the synthetic data as "test"
    metrics = evaluator.evaluate(
        {"AAPL": synthetic_features}, "2023-06-01", "2023-12-31"
    )

    for key in ("accuracy", "precision", "recall", "f1", "auc_roc", "n_samples"):
        assert key in metrics, f"Missing metric: {key}"


def test_evaluator_empty_test_set(trainer_config, synthetic_features):
    trainer = ModelTrainer(trainer_config)
    trainer.train(synthetic_features[FEATURE_COLS], synthetic_features["target"])

    evaluator = Evaluator(trainer.model, FEATURE_COLS)
    # Date range with no data
    metrics = evaluator.evaluate(
        {"AAPL": synthetic_features}, "2030-01-01", "2030-12-31"
    )
    assert metrics == {}
