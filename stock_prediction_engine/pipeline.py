"""
pipeline.py – End-to-end orchestration of the stock prediction workflow.

Stages
------
1. Ingest  – download OHLCV data for the configured universe
2. Feature – compute technical indicators
3. Dataset – build labelled, leakage-free train / test sets
4. Train   – fit LightGBM; save model artifact
5. Evaluate– report classification metrics on the held-out test set
6. Predict – score the latest available row for each ticker

Each stage is a discrete, independently callable function so any step can
be re-run in isolation without re-executing the whole pipeline.

Usage
-----
    # Full pipeline from CLI:
    python -m stock_prediction_engine.pipeline

    # From Python:
    from stock_prediction_engine.pipeline import run
    results = run()
"""

import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd

from stock_prediction_engine import config
from stock_prediction_engine import dashboard_export
from stock_prediction_engine.data_loader import DataLoader
from stock_prediction_engine.dataset_builder import DatasetBuilder
from stock_prediction_engine.evaluate import evaluate, print_report, save_metrics
from stock_prediction_engine.predict import Predictor
from stock_prediction_engine.train_model import (
    feature_importance,
    load_model,
    save_model,
    train,
)

logger = logging.getLogger(__name__)


# ── Individual stage functions ────────────────────────────────────────────────


def stage_ingest(
    tickers: Optional[list[str]] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    cache_dir: Optional[str] = None,
) -> dict[str, pd.DataFrame]:
    """Stage 1 – Download OHLCV data."""
    logger.info("[1/6] Data ingestion")
    loader = DataLoader(cache_dir=cache_dir)
    return loader.fetch(
        tickers or config.TICKERS,
        start  or config.TRAIN_START,
        end    or date.today().isoformat(),
    )


def stage_build_dataset(
    ticker_dfs: dict[str, pd.DataFrame],
    test_start: Optional[str] = None,
) -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Stage 2+3 – Feature engineering + dataset assembly.

    Returns
    -------
    train_df, test_df, feature_cols
    """
    logger.info("[2/6] Feature engineering + dataset assembly")
    builder = DatasetBuilder()
    dataset = builder.build(ticker_dfs)
    feature_cols = [c for c in dataset.columns if c not in ("target", "ticker")]
    train_df, test_df = builder.split(
        dataset, test_start=test_start or config.TEST_START
    )
    return train_df, test_df, feature_cols


def stage_train(
    train_df: pd.DataFrame,
    feature_cols: list[str],
    model_path: Optional[Path] = None,
):
    """Stage 4 – Model training."""
    logger.info("[4/6] Model training")
    builder  = DatasetBuilder()
    X_tr, y_tr = builder.get_X_y(train_df, feature_cols)
    model = train(X_tr, y_tr)
    save_model(model, path=model_path)
    return model


def stage_evaluate(
    model,
    test_df: pd.DataFrame,
    feature_cols: list[str],
) -> dict:
    """Stage 5 – Evaluation on held-out test set."""
    logger.info("[5/6] Evaluation")
    builder  = DatasetBuilder()
    X_te, y_te = builder.get_X_y(test_df, feature_cols)
    metrics = evaluate(model, X_te, y_te)
    print_report(y_te, model.predict(X_te))
    return metrics


def stage_predict(
    model,
    tickers: Optional[list[str]] = None,
) -> pd.DataFrame:
    """Stage 6 – Generate next-day predictions for the universe."""
    logger.info("[6/6] Prediction")
    loader    = DataLoader()
    predictor = Predictor(model=model)

    end_date   = date.today().isoformat()
    start_date = (date.today() - timedelta(days=150)).isoformat()

    ticker_dfs = loader.fetch(
        tickers or config.TICKERS, start_date, end_date
    )
    return predictor.predict_latest(ticker_dfs)


# ── Orchestrator ──────────────────────────────────────────────────────────────


def run(
    tickers: Optional[list[str]] = None,
    train_start: Optional[str]   = None,
    test_start:  Optional[str]   = None,
    cache_dir:   Optional[str]   = None,
    model_path:  Optional[Path]  = None,
    skip_train:  bool             = False,
) -> dict:
    """Execute the full prediction pipeline and return a result bundle.

    Parameters
    ----------
    tickers      : override ``config.TICKERS``
    train_start  : override ``config.TRAIN_START``
    test_start   : override ``config.TEST_START``
    cache_dir    : directory for raw CSV cache (None = no cache)
    model_path   : where to save / load the model artifact
    skip_train   : if True, load a previously trained model instead of retraining

    Returns
    -------
    dict with keys: "metrics", "predictions", "feature_importance"
    """
    _log_separator("PIPELINE START")

    # 1 – Ingest
    ticker_dfs = stage_ingest(
        tickers    = tickers,
        start      = train_start or config.TRAIN_START,
        cache_dir  = cache_dir,
    )

    # 2+3 – Feature engineering + dataset
    train_df, test_df, feature_cols = stage_build_dataset(
        ticker_dfs, test_start=test_start
    )

    # 4 – Train (or load)
    if skip_train:
        logger.info("[4/6] Loading existing model (skip_train=True)")
        model = load_model(path=model_path)
    else:
        model = stage_train(train_df, feature_cols, model_path=model_path)

    # 5 – Evaluate
    metrics = stage_evaluate(model, test_df, feature_cols)
    save_metrics(metrics)

    _log_separator("METRICS")
    for k, v in metrics.items():
        logger.info("  %-12s %s", k, v)

    # 6 – Predict
    preds = stage_predict(model, tickers=tickers)

    _log_separator("TOP PREDICTIONS")
    if not preds.empty:
        logger.info("\n%s", preds.head(10).to_string(index=False))

    imp = feature_importance(model, feature_cols)

    # Export clean CSVs that the browser dashboard reads via fetch()
    dashboard_export.export_all(predictions=preds, metrics=metrics)

    _log_separator("PIPELINE COMPLETE")

    return {
        "metrics":            metrics,
        "predictions":        preds,
        "feature_importance": imp,
    }


def _log_separator(label: str) -> None:
    logger.info("=" * 55)
    logger.info("  %s", label)
    logger.info("=" * 55)


# ── Script entry point ────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    parser = argparse.ArgumentParser(description="Stock prediction pipeline")
    parser.add_argument("--skip-train", action="store_true",
                        help="Load existing model instead of retraining")
    parser.add_argument("--tickers", nargs="*",
                        help="Override ticker list (e.g. --tickers AAPL MSFT)")
    parser.add_argument("--test-start", default=None,
                        help="Test window start date YYYY-MM-DD")
    args = parser.parse_args()

    results = run(
        tickers     = args.tickers,
        test_start  = args.test_start,
        skip_train  = args.skip_train,
    )

    print("\n--- Predictions ---")
    print(results["predictions"].to_string(index=False))
    print("\n--- Metrics ---")
    for k, v in results["metrics"].items():
        print(f"  {k:<14} {v}")

    sys.exit(0)
