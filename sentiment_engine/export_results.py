"""
sentiment_engine/export_results.py
====================================
Write sentiment engine outputs to dashboard/data/ in stable CSV schemas.

Three outputs
-------------
sentiment_predictions.csv   – one row per (ticker, date); latest predictions
sentiment_metrics.csv        – append-only run history (accuracy, AUC, F1 …)
sentiment_feature_snapshot.csv – most recent feature values per ticker

All paths default to config constants but can be overridden for testing.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from sentiment_engine.config import (
    DASHBOARD_DATA_DIR,
    METRICS_CSV_PATH,
    PREDICTIONS_CSV_PATH,
    SNAPSHOT_CSV_PATH,
)
from shared.logger import get_logger

logger = get_logger(__name__)

# ── Schema definitions ────────────────────────────────────────────────────────

PREDICTIONS_COLS = [
    "date", "ticker", "pred_date",
    "direction", "prob_up", "confidence", "signal",
]

METRICS_COLS = [
    "run_timestamp", "n_train", "n_test",
    "accuracy", "roc_auc", "f1",
    "n_positive", "positive_rate",
]

SNAPSHOT_COLS = [
    "snapshot_date", "ticker",
    "vader_mean", "vader_std", "vader_pos_ratio", "vader_neg_ratio",
    "headline_count",
    "vader_mean_3d", "vader_mean_5d", "vader_momentum_3d",
    "finbert_pos_mean", "finbert_neg_mean", "finbert_neu_mean",
]


# ── Helpers ───────────────────────────────────────────────────────────────────

def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _align_cols(df: pd.DataFrame, schema: list[str]) -> pd.DataFrame:
    """Return df reindexed to schema columns; missing cols become NaN."""
    return df.reindex(columns=schema)


# ── Public exporters ──────────────────────────────────────────────────────────

def export_predictions(
    preds_df: pd.DataFrame,
    path: Path | None = None,
) -> Path:
    """Write (overwrite) sentiment predictions CSV.

    Parameters
    ----------
    preds_df : output of SentimentPredictor.predict()
    path     : override destination (defaults to config.PREDICTIONS_CSV_PATH)
    """
    path = Path(path or PREDICTIONS_CSV_PATH)
    _ensure_parent(path)
    out = _align_cols(preds_df, PREDICTIONS_COLS)
    out.to_csv(path, index=False)
    logger.info("Predictions written to %s (%d rows)", path, len(out))
    return path


def export_metrics(
    metrics: dict[str, Any],
    n_train: int = 0,
    n_test: int = 0,
    path: Path | None = None,
) -> Path:
    """Append a metrics row to the run-history CSV.

    Creates the file with headers on first call; appends on subsequent calls.
    Thread-safety note: not designed for concurrent writes.
    """
    path = Path(path or METRICS_CSV_PATH)
    _ensure_parent(path)

    row = {
        "run_timestamp": datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "n_train":       n_train,
        "n_test":        n_test,
        "accuracy":      metrics.get("accuracy", ""),
        "roc_auc":       metrics.get("roc_auc", ""),
        "f1":            metrics.get("f1", ""),
        "n_positive":    metrics.get("n_positive", ""),
        "positive_rate": metrics.get("positive_rate", ""),
    }

    write_header = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=METRICS_COLS)
        if write_header:
            writer.writeheader()
        writer.writerow(row)

    logger.info("Metrics appended to %s", path)
    return path


def export_snapshot(
    features_df: pd.DataFrame,
    snapshot_date: str | None = None,
    path: Path | None = None,
) -> Path:
    """Write (overwrite) the latest feature-value snapshot per ticker.

    Parameters
    ----------
    features_df   : aggregated daily features (output of add_rolling_features)
    snapshot_date : ISO date string for the snapshot; defaults to latest in df
    path          : override destination
    """
    path = Path(path or SNAPSHOT_CSV_PATH)
    _ensure_parent(path)

    df = features_df.copy()
    df["date"] = pd.to_datetime(df["date"])

    if snapshot_date is not None:
        snap_dt = pd.Timestamp(snapshot_date)
    else:
        snap_dt = df["date"].max()

    snap = df[df["date"] == snap_dt].copy()
    snap.rename(columns={"date": "snapshot_date"}, inplace=True)

    out = _align_cols(snap, SNAPSHOT_COLS)
    out.to_csv(path, index=False)
    logger.info(
        "Feature snapshot written to %s (date=%s, %d tickers)",
        path,
        snap_dt.date(),
        len(out),
    )
    return path
