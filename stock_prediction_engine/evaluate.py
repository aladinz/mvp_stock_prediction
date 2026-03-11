"""
evaluate.py – Classification metrics, reporting, and persistence.

Public API
----------
compute_metrics(model, X, y)              → dict
    Core function: accuracy, precision, recall, F1, ROC-AUC.
    Called by both evaluate() and walk_forward_validate() in train_model.py.

evaluate(model, X_test, y_test)           → dict
    Alias of compute_metrics with empty-set guard and logging.

print_report(y_true, y_pred)              → None
    Full sklearn classification report to stdout.

print_wfv_summary(wfv_report)             → None
    Human-readable walk-forward validation summary.

save_metrics(metrics, path)               → Path
load_metrics(path)                        → dict
"""

import json
import logging
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from stock_prediction_engine import config

logger = logging.getLogger(__name__)

_DEFAULT_METRICS_PATH = config.MODELS_DIR / "metrics.json"


# ── Core metric computation ───────────────────────────────────────────────────


def compute_metrics(model, X: pd.DataFrame, y: pd.Series) -> dict:
    """Compute binary classification metrics for a fitted model.

    This is the single canonical metrics function used both by evaluate()
    and by walk_forward_validate() in train_model.py.

    Parameters
    ----------
    model : fitted sklearn-compatible classifier (must support predict_proba)
    X     : feature matrix
    y     : true binary labels (0 = down, 1 = up)

    Returns
    -------
    dict with keys: accuracy, precision, recall, f1, auc_roc, n_samples
    """
    y_pred = model.predict(X)
    y_prob = model.predict_proba(X)[:, 1]

    return {
        "accuracy":  round(float(accuracy_score(y, y_pred)), 4),
        "precision": round(float(precision_score(y, y_pred, zero_division=0)), 4),
        "recall":    round(float(recall_score(y, y_pred, zero_division=0)), 4),
        "f1":        round(float(f1_score(y, y_pred, zero_division=0)), 4),
        "auc_roc":   round(float(roc_auc_score(y, y_prob)), 4),
        "n_samples": int(len(X)),
    }


# ── Public evaluation entry point ────────────────────────────────────────────


def evaluate(model, X_test: pd.DataFrame, y_test: pd.Series) -> dict:
    """Score *model* on the held-out test set and return metrics.

    Thin wrapper around compute_metrics with an empty-set guard.
    """
    if X_test.empty:
        logger.warning("Empty test set – skipping evaluation")
        return {}

    metrics = compute_metrics(model, X_test, y_test)
    logger.info("Test-set evaluation: %s", metrics)
    return metrics


# ── Reporting ─────────────────────────────────────────────────────────────────


def print_report(
    y_true: pd.Series,
    y_pred,
    *,
    label_names: Optional[list[str]] = None,
) -> None:
    """Print a full sklearn classification report to stdout."""
    labels = label_names or ["down (0)", "up (1)"]
    print("\n" + "─" * 55)
    print("  Classification Report")
    print("─" * 55)
    print(classification_report(y_true, y_pred, target_names=labels))


def print_wfv_summary(wfv_report: pd.DataFrame) -> None:
    """Print a human-readable walk-forward validation summary.

    Parameters
    ----------
    wfv_report : DataFrame returned by train_model.walk_forward_validate()
    """
    metric_cols = ["accuracy", "precision", "recall", "f1", "auc_roc"]

    print("\n" + "═" * 70)
    print("  Walk-Forward Validation Results")
    print("═" * 70)
    print(wfv_report.to_string(index=False))

    print("\n" + "─" * 55)
    print("  Cross-Fold Summary  (mean ± std)")
    print("─" * 55)
    for col in metric_cols:
        mean = wfv_report[col].mean()
        std  = wfv_report[col].std()
        bar  = _ascii_bar(mean, width=20)
        print(f"  {col:<12}  {mean:.4f} ± {std:.4f}  {bar}")
    print()


def _ascii_bar(value: float, width: int = 20) -> str:
    """Render a value in [0, 1] as a simple ASCII bar."""
    filled = int(round(value * width))
    return "[" + "█" * filled + "░" * (width - filled) + "]"


# ── Persistence ───────────────────────────────────────────────────────────────


def save_metrics(
    metrics: dict,
    path: Optional[Path] = None,
) -> Path:
    """Persist metrics dict to a JSON file."""
    out = Path(path) if path else _DEFAULT_METRICS_PATH
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w") as fh:
        json.dump(metrics, fh, indent=2)
    logger.info("Metrics saved → %s", out)
    return out


def load_metrics(path: Optional[Path] = None) -> dict:
    """Load previously saved metrics from disk."""
    src = Path(path) if path else _DEFAULT_METRICS_PATH
    if not src.exists():
        raise FileNotFoundError(f"No metrics file at {src}")
    with open(src) as fh:
        return json.load(fh)


# ── Script entry point ────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from stock_prediction_engine.data_loader import DataLoader
    from stock_prediction_engine.dataset_builder import DatasetBuilder
    from stock_prediction_engine.train_model import load_model

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    loader  = DataLoader()
    builder = DatasetBuilder()
    model   = load_model()

    ticker_dfs   = loader.fetch(config.TICKERS, config.TRAIN_START, config.TEST_START)
    dataset      = builder.build(ticker_dfs)
    feature_cols = [c for c in dataset.columns if c not in ("target", "ticker")]
    _, test_df   = builder.split(dataset, test_start=config.TEST_START)

    X_te, y_te = builder.get_X_y(test_df, feature_cols)
    metrics = evaluate(model, X_te, y_te)

    print_report(y_te, model.predict(X_te))
    print("\nSummary metrics:", metrics)
    save_metrics(metrics)
    sys.exit(0)
