import pytest

from src.evaluation.interactive_history import load_evaluations, save_evaluation


def forecast(ticker):
    return {
        "ticker": ticker,
        "as_of": "2026-12-04",
        "forecasts": [
            {
                "trading_days": horizon,
                "model": "LogisticRegression",
                "holdout_training_samples": 100,
                "holdout_start": "2025-01-01",
                "holdout_end": "2026-11-01",
                "holdout_outcome_end": "2026-11-30",
                "holdout_accuracy": 0.6,
                "holdout_precision": None,
                "holdout_recall": 0.7,
                "holdout_f1": 0.5,
                "holdout_auc_roc": None,
                "holdout_samples": 20,
            }
            for horizon in (1, 5, 10, 21)
        ],
    }


def test_history_persists_all_horizons_and_supports_filters_and_pages(tmp_path):
    path = tmp_path / "history.sqlite3"
    assert load_evaluations(path) == {"rows": [], "has_more": False}
    save_evaluation(path, forecast("AMZN"))
    save_evaluation(path, forecast("NVDA"))

    first = load_evaluations(path, limit=3)
    second = load_evaluations(path, offset=3, limit=3)
    assert first["has_more"]
    assert len(first["rows"]) == len(second["rows"]) == 3
    assert first["rows"][0]["ticker"] == "NVDA"
    filtered = load_evaluations(path, ticker="AMZN", horizon=5)
    assert len(filtered["rows"]) == 1
    row = filtered["rows"][0]
    assert row["horizon"] == 5
    assert row["model"] == "LogisticRegression"
    assert row["training_samples"] == 100
    assert row["outcome_end"] == "2026-11-30"
    assert row["precision"] is None
    assert row["auc_roc"] is None


def test_invalid_forecast_does_not_save_partial_run(tmp_path):
    path = tmp_path / "history.sqlite3"
    invalid = forecast("AMZN")
    del invalid["forecasts"][1]["holdout_recall"]
    with pytest.raises(KeyError):
        save_evaluation(path, invalid)
    assert load_evaluations(path)["rows"] == []
