"""
sentiment_engine/train_sentiment_model.py
==========================================
Train, evaluate, save, and load the sentiment classification model.

Model hierarchy
---------------
1. LightGBM (preferred)   – robust on small tabular datasets, handles NaN natively
2. Logistic Regression    – fallback if lightgbm is not installed; needs imputation

Both are wrapped in a sklearn Pipeline so the interface is identical.

Public API
----------
SentimentModelTrainer
    .train(X_train, y_train)            -> fitted sklearn Pipeline
    .evaluate(model, X_test, y_test)    -> dict  (accuracy, roc_auc, f1, …)
    .save(model, path)
    .load(path)                         -> fitted sklearn Pipeline
"""

from __future__ import annotations

import pickle
import warnings
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from sentiment_engine.config import FEATURE_COLS, LGBM_PARAMS, LR_PARAMS, MODEL_DIR
from shared.logger import get_logger

logger = get_logger(__name__)

# ── LightGBM availability check ───────────────────────────────────────────────
try:
    from lightgbm import LGBMClassifier

    HAS_LGBM = True
except ImportError:  # pragma: no cover
    HAS_LGBM = False


# ── Helpers ───────────────────────────────────────────────────────────────────

def _build_lgbm_pipeline() -> Pipeline:
    """LightGBM handles NaN natively; only an imputer is added for safety."""
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("clf",     LGBMClassifier(**LGBM_PARAMS)),
        ]
    )


def _build_lr_pipeline() -> Pipeline:
    """Logistic Regression requires imputation + scaling."""
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler",  StandardScaler()),
            ("clf",     LogisticRegression(**LR_PARAMS)),
        ]
    )


def _select_feature_cols(df: pd.DataFrame) -> list[str]:
    """Return FEATURE_COLS that are actually present in df."""
    return [c for c in FEATURE_COLS if c in df.columns]


# ── Trainer class ─────────────────────────────────────────────────────────────

class SentimentModelTrainer:
    """Encapsulates training, evaluation, persistence of the sentiment model."""

    def __init__(self, use_lgbm: bool = True) -> None:
        self.use_lgbm = use_lgbm and HAS_LGBM
        if use_lgbm and not HAS_LGBM:
            logger.warning("LightGBM not installed – using Logistic Regression.")

    # -- training -------------------------------------------------------------

    def train(
        self,
        X_train: pd.DataFrame | np.ndarray,
        y_train: pd.Series | np.ndarray,
    ) -> Pipeline:
        """Fit and return a trained sklearn Pipeline."""
        pipeline = _build_lgbm_pipeline() if self.use_lgbm else _build_lr_pipeline()
        logger.info(
            "Training sentiment model (%s) on %d samples, %d features …",
            "LightGBM" if self.use_lgbm else "LogisticRegression",
            len(y_train),
            X_train.shape[1] if hasattr(X_train, "shape") else "?",
        )
        pipeline.fit(X_train, y_train)
        logger.info("Training complete.")
        return pipeline

    # -- evaluation -----------------------------------------------------------

    def evaluate(
        self,
        model: Pipeline,
        X_test: pd.DataFrame | np.ndarray,
        y_test: pd.Series | np.ndarray,
    ) -> dict[str, Any]:
        """Return classification metrics dict.

        Keys: accuracy, roc_auc, f1, n_test, n_positive, positive_rate
        """
        y_pred  = model.predict(X_test)
        y_proba = model.predict_proba(X_test)[:, 1]

        n_test    = int(len(y_test))
        n_pos     = int(np.sum(y_test))
        accuracy  = float(accuracy_score(y_test, y_pred))
        f1        = float(f1_score(y_test, y_pred, zero_division=0))

        try:
            roc_auc = float(roc_auc_score(y_test, y_proba))
        except ValueError:
            roc_auc = float("nan")

        metrics = {
            "accuracy":      round(accuracy, 4),
            "roc_auc":       round(roc_auc, 4),
            "f1":            round(f1, 4),
            "n_test":        n_test,
            "n_positive":    n_pos,
            "positive_rate": round(n_pos / n_test, 4) if n_test else 0.0,
        }
        logger.info("Evaluation metrics: %s", metrics)
        return metrics

    # -- persistence ----------------------------------------------------------

    @staticmethod
    def save(model: Pipeline, path: Path | None = None) -> Path:
        """Pickle the fitted model and return the saved path."""
        path = path or (MODEL_DIR / "sentiment_model.pkl")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump(model, fh)
        logger.info("Model saved to %s", path)
        return path

    @staticmethod
    def load(path: Path | None = None) -> Pipeline:
        """Load and return a previously saved model."""
        path = path or (MODEL_DIR / "sentiment_model.pkl")
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(f"No saved model found at {path}")
        with open(path, "rb") as fh:
            model = pickle.load(fh)
        logger.info("Model loaded from %s", path)
        return model


# ── Module-level convenience helpers ─────────────────────────────────────────

def prepare_matrices(
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.Series]:
    """Extract (X, y) from a dataset DataFrame produced by dataset_builder."""
    feature_cols = _select_feature_cols(df)
    X = df[feature_cols]
    y = df["target"].astype(int)
    return X, y
