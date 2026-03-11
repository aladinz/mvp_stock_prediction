"""
train_model.py – Full ML pipeline for training a LightGBM direction classifier.

Public API
----------
train(X, y, X_val, y_val)                  → LGBMClassifier
    Fit with early stopping on a held-out validation slice.

walk_forward_validate(X, y, feature_cols)  → pd.DataFrame
    Expanding-window walk-forward cross-validation; returns per-fold metrics.

tune_hyperparameters(X, y, feature_cols)   → dict
    Randomised search over LGBM_PARAM_GRID; returns best param dict.

feature_importance(model, feature_names)   → pd.DataFrame
    Gain-based feature importance, sorted descending.

save_model(model, path)                    → Path
load_model(path)                           → LGBMClassifier

Reproducibility
---------------
All stochastic operations are seeded via config.RANDOM_SEED.  The
train/validation split is time-ordered (shuffle=False) to preserve temporal
structure and eliminate leakage.
"""

import logging
import random
from pathlib import Path
from typing import Optional

import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import ParameterSampler

from stock_prediction_engine import config
from stock_prediction_engine.evaluate import compute_metrics

logger = logging.getLogger(__name__)

# Seed Python / NumPy once at import time for reproducibility
random.seed(config.RANDOM_SEED)
np.random.seed(config.RANDOM_SEED)

# LightGBM callbacks reused in every fit() call
_EARLY_STOP = lgb.early_stopping(stopping_rounds=30, verbose=False)
_LOG_EVAL   = lgb.log_evaluation(period=0)   # silent


# ── Core training ─────────────────────────────────────────────────────────────


def train(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: Optional[pd.DataFrame] = None,
    y_val: Optional[pd.Series] = None,
    params: Optional[dict] = None,
) -> lgb.LGBMClassifier:
    """Fit a LightGBM classifier with early stopping.

    Parameters
    ----------
    X_train, y_train : training feature matrix and labels
    X_val, y_val     : validation set for early stopping.
                       If None, the last VALIDATION_FRACTION of X_train is used.
    params           : hyperparameters dict; falls back to config.LGBM_PARAMS.

    Returns
    -------
    Fitted LGBMClassifier (best_iteration_ is set by early stopping).
    """
    if X_val is None or y_val is None:
        split = int(len(X_train) * (1 - config.VALIDATION_FRACTION))
        X_val,   y_val   = X_train.iloc[split:], y_train.iloc[split:]
        X_train, y_train = X_train.iloc[:split], y_train.iloc[:split]

    model_params = {**config.LGBM_PARAMS, **(params or {})}
    model_params["random_state"] = config.RANDOM_SEED   # enforce reproducibility

    model = lgb.LGBMClassifier(**model_params)
    model.fit(
        X_train, y_train,
        eval_set=[(X_val, y_val)],
        callbacks=[_EARLY_STOP, _LOG_EVAL],
    )

    logger.info(
        "Trained LGBMClassifier  best_iter=%d  train=%d  val=%d  features=%d",
        model.best_iteration_,
        len(X_train), len(X_val),
        X_train.shape[1],
    )
    return model


# ── Walk-forward validation ───────────────────────────────────────────────────


def walk_forward_validate(
    X: pd.DataFrame,
    y: pd.Series,
    feature_cols: list[str],
    n_folds: Optional[int] = None,
    min_train_size: Optional[int] = None,
    params: Optional[dict] = None,
) -> pd.DataFrame:
    """Expanding-window walk-forward cross-validation for time-series data.

    The dataset is divided into *n_folds* contiguous slices.  In each fold the
    model is trained on all data up to the fold boundary and evaluated on the
    next slice only – no future data ever enters the training window.

    Parameters
    ----------
    X, y          : full feature matrix and label vector (temporally ordered)
    feature_cols  : columns to use as predictors
    n_folds       : number of folds (default: config.WFV_N_FOLDS)
    min_train_size: minimum rows in the first training window
                    (default: config.WFV_MIN_TRAIN_SIZE)
    params        : hyperparameters; falls back to config.LGBM_PARAMS

    Returns
    -------
    pd.DataFrame with one row per fold and columns:
        fold, train_start, train_end, val_start, val_end,
        accuracy, precision, recall, f1, auc_roc, n_val_samples
    """
    n_folds        = n_folds        or config.WFV_N_FOLDS
    min_train_size = min_train_size or config.WFV_MIN_TRAIN_SIZE

    n_total   = len(X)
    fold_size = (n_total - min_train_size) // n_folds

    if fold_size <= 0:
        raise ValueError(
            f"Not enough data for walk-forward validation. "
            f"n_total={n_total}, min_train_size={min_train_size}, n_folds={n_folds}"
        )

    results: list[dict] = []

    for fold in range(n_folds):
        train_end_idx = min_train_size + fold * fold_size
        val_end_idx   = train_end_idx + fold_size

        X_tr = X[feature_cols].iloc[:train_end_idx]
        y_tr = y.iloc[:train_end_idx]
        X_vl = X[feature_cols].iloc[train_end_idx:val_end_idx]
        y_vl = y.iloc[train_end_idx:val_end_idx]

        logger.info(
            "WFV fold %d/%d  train=[0:%d]  val=[%d:%d]",
            fold + 1, n_folds, train_end_idx, train_end_idx, val_end_idx,
        )

        fold_model = train(X_tr, y_tr, params=params)
        metrics    = compute_metrics(fold_model, X_vl, y_vl)

        results.append({
            "fold":          fold + 1,
            "train_start":   str(X.index[0])[:10],
            "train_end":     str(X.index[train_end_idx - 1])[:10],
            "val_start":     str(X.index[train_end_idx])[:10],
            "val_end":       str(X.index[val_end_idx - 1])[:10],
            "n_val_samples": len(X_vl),
            **metrics,
        })

    report = pd.DataFrame(results)

    logger.info(
        "Walk-forward summary  auc_roc=%.4f±%.4f  accuracy=%.4f±%.4f",
        report["auc_roc"].mean(),  report["auc_roc"].std(),
        report["accuracy"].mean(), report["accuracy"].std(),
    )
    return report


# ── Hyperparameter tuning ─────────────────────────────────────────────────────


def tune_hyperparameters(
    X: pd.DataFrame,
    y: pd.Series,
    feature_cols: list[str],
    n_iter: Optional[int] = None,
    param_grid: Optional[dict] = None,
) -> dict:
    """Randomised hyperparameter search scored by mean AUC-ROC across WFV folds.

    Uses a time-respecting expanding-window split internally so no future
    data contaminates the search.

    Parameters
    ----------
    X, y         : full feature matrix and label vector
    feature_cols : predictor columns
    n_iter       : number of random parameter combinations to try
                   (default: config.LGBM_TUNE_N_ITER)
    param_grid   : search space dict; defaults to config.LGBM_PARAM_GRID

    Returns
    -------
    dict – best hyperparameter combination found.
    """
    n_iter     = n_iter     or config.LGBM_TUNE_N_ITER
    param_grid = param_grid or config.LGBM_PARAM_GRID

    sampler = ParameterSampler(
        param_grid,
        n_iter=n_iter,
        random_state=config.RANDOM_SEED,
    )

    best_score:  float = -1.0
    best_params: dict  = {}

    logger.info("Hyperparameter search: %d iterations", n_iter)

    for i, candidate in enumerate(sampler, 1):
        try:
            folds = walk_forward_validate(
                X, y, feature_cols,
                n_folds=3,          # fast inner CV; full WFV is done post-tuning
                params=candidate,
            )
            mean_auc = float(folds["auc_roc"].mean())
        except Exception as exc:
            logger.warning("Candidate %d failed: %s", i, exc)
            continue

        logger.info("  [%2d/%d]  auc_roc=%.4f  params=%s", i, n_iter, mean_auc, candidate)

        if mean_auc > best_score:
            best_score  = mean_auc
            best_params = candidate

    if not best_params:
        logger.warning("All candidates failed – falling back to config.LGBM_PARAMS")
        return dict(config.LGBM_PARAMS)

    logger.info("Best params (auc_roc=%.4f): %s", best_score, best_params)
    return best_params


# ── Feature importance ────────────────────────────────────────────────────────


def feature_importance(
    model: lgb.LGBMClassifier,
    feature_names: list[str],
    top_n: int = 20,
    importance_type: str = "gain",
) -> pd.DataFrame:
    """Return a ranked DataFrame of LightGBM feature importances.

    Parameters
    ----------
    model           : fitted LGBMClassifier
    feature_names   : list of feature column names (must match training order)
    top_n           : number of top features to return
    importance_type : "gain" (default) or "split"

    Returns
    -------
    pd.DataFrame with columns [feature, importance, importance_pct]
    """
    raw_imp = model.booster_.feature_importance(importance_type=importance_type)
    imp = pd.DataFrame({"feature": feature_names, "importance": raw_imp})
    imp["importance_pct"] = (imp["importance"] / imp["importance"].sum() * 100).round(2)
    return (
        imp.sort_values("importance", ascending=False)
        .head(top_n)
        .reset_index(drop=True)
    )


# ── Model persistence ─────────────────────────────────────────────────────────


def save_model(model: lgb.LGBMClassifier, path: Optional[Path] = None) -> Path:
    """Serialise *model* with joblib. Defaults to config.MODEL_PATH."""
    save_path = Path(path) if path else config.MODEL_PATH
    save_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, save_path)
    logger.info("Model saved → %s", save_path)
    return save_path


def load_model(path: Optional[Path] = None) -> lgb.LGBMClassifier:
    """Deserialise a saved model from disk. Defaults to config.MODEL_PATH."""
    load_path = Path(path) if path else config.MODEL_PATH
    if not load_path.exists():
        raise FileNotFoundError(
            f"No model artifact at {load_path}. Run train_model.py first."
        )
    model = joblib.load(load_path)
    logger.info("Model loaded ← %s", load_path)
    return model


# ── Script entry point ────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from stock_prediction_engine.data_loader import DataLoader
    from stock_prediction_engine.dataset_builder import DatasetBuilder
    from stock_prediction_engine.evaluate import print_report, save_metrics

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    loader  = DataLoader()
    builder = DatasetBuilder()

    logger.info("Downloading data …")
    ticker_dfs = loader.fetch(config.TICKERS, config.TRAIN_START, config.TEST_START)

    logger.info("Building dataset …")
    dataset      = builder.build(ticker_dfs)
    feature_cols = [c for c in dataset.columns if c not in ("target", "ticker")]
    train_df, test_df = builder.split(dataset, test_start=config.TEST_START)

    X_tr, y_tr = builder.get_X_y(train_df, feature_cols)
    X_te, y_te = builder.get_X_y(test_df,  feature_cols)

    # ── Walk-forward validation ───────────────────────────────────────────────
    logger.info("Running walk-forward validation …")
    wfv_report = walk_forward_validate(X_tr, y_tr, feature_cols)
    print("\n── Walk-Forward Validation ──")
    print(wfv_report.to_string(index=False))
    wfv_report.to_csv(config.MODELS_DIR / "wfv_report.csv", index=False)

    # ── Hyperparameter tuning ─────────────────────────────────────────────────
    logger.info("Tuning hyperparameters …")
    best_params = tune_hyperparameters(X_tr, y_tr, feature_cols)

    # ── Final model on full training set ─────────────────────────────────────
    logger.info("Training final model with best params …")
    model = train(X_tr, y_tr, params=best_params)
    save_model(model)

    # ── Feature importance ────────────────────────────────────────────────────
    imp = feature_importance(model, feature_cols)
    print("\n── Top Feature Importances (gain) ──")
    print(imp.to_string(index=False))
    imp.to_csv(config.MODELS_DIR / "feature_importance.csv", index=False)

    # ── Test-set evaluation ───────────────────────────────────────────────────
    from stock_prediction_engine.evaluate import evaluate
    metrics = evaluate(model, X_te, y_te)
    print_report(y_te, model.predict(X_te))
    save_metrics(metrics)

    sys.exit(0)
