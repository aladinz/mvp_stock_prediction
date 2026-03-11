"""
sentiment_engine/predict_sentiment.py
=======================================
Load a trained model and produce ticker-level directional predictions
from a news DataFrame.

Output columns:
    date, ticker, pred_date, direction, prob_up, confidence, signal

Signals match config.SIGNAL_THRESHOLDS:
    Strong Buy  prob_up ≥ 0.70
    Buy         prob_up ≥ 0.60
    Watch       prob_up ≥ 0.45
    Sell        prob_up ≥ 0.30
    Strong Sell prob_up <  0.30
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from sentiment_engine.config import (
    FEATURE_COLS,
    MODEL_DIR,
    SIGNAL_THRESHOLDS,
    TEST_START,
    TICKERS,
)
from sentiment_engine.aggregate_features import add_rolling_features, aggregate_daily
from sentiment_engine.dataset_builder import load_price_targets
from sentiment_engine.sentiment_features import score_headlines
from sentiment_engine.text_cleaning import clean_series
from sentiment_engine.train_sentiment_model import SentimentModelTrainer, prepare_matrices
from shared.logger import get_logger
from shared.validation import require_columns

logger = get_logger(__name__)


# ── Signal label helper ───────────────────────────────────────────────────────

def _signal_label(prob_up: float) -> str:
    """Map probability to human-readable signal string."""
    thresholds = SIGNAL_THRESHOLDS              # list[(label, min_prob)]
    for label, min_prob in sorted(thresholds, key=lambda x: x[1], reverse=True):
        if prob_up >= min_prob:
            return label
    return thresholds[-1][0]                    # lowest label


# ── Predictor class ───────────────────────────────────────────────────────────

class SentimentPredictor:
    """Run inference on new headlines using a saved model."""

    def __init__(self, model_path: Path | None = None) -> None:
        self.model_path = model_path or (MODEL_DIR / "sentiment_model.pkl")
        self._model: Any = None

    def _load_model(self) -> Any:
        if self._model is None:
            self._model = SentimentModelTrainer.load(self.model_path)
        return self._model

    def predict(self, news_df: pd.DataFrame) -> pd.DataFrame:
        """Compute predictions from raw news headlines.

        Parameters
        ----------
        news_df : pd.DataFrame
            Required columns: date, ticker, headline.
            Typically covers the most recent trading day(s).

        Returns
        -------
        pd.DataFrame
            Columns: date, ticker, pred_date, direction, prob_up, confidence, signal
        """
        require_columns(news_df, ["date", "ticker", "headline"], context="predict()")

        # 1. Score headlines with VADER/FinBERT
        logger.info("Scoring %d headlines …", len(news_df))
        scored = score_headlines(news_df)

        # 2. Aggregate to daily ticker features
        agg = aggregate_daily(scored)
        agg = add_rolling_features(agg)

        # 3. Build feature matrix
        feature_cols = [c for c in FEATURE_COLS if c in agg.columns]
        if not feature_cols:
            raise ValueError("No FEATURE_COLS found in aggregated DataFrame.")

        X = agg[feature_cols]
        model = self._load_model()

        # 4. Predict
        probs = model.predict_proba(X)[:, 1]          # prob of class 1 (up)
        preds = (probs >= 0.5).astype(int)

        # 5. Assemble output
        result = agg[["date", "ticker"]].copy()
        result["pred_date"]  = result["date"] + pd.Timedelta(days=1)
        result["direction"]  = pd.array(
            ["UP" if p == 1 else "DOWN" for p in preds], dtype="object"
        )
        result["prob_up"]    = np.round(probs, 4)
        result["confidence"] = np.round(np.abs(probs - 0.5) * 2, 4)  # [0,1]
        result["signal"]     = result["prob_up"].map(_signal_label)

        result.sort_values(["date", "ticker"], inplace=True)
        result.reset_index(drop=True, inplace=True)
        return result

    def predict_latest(self, news_df: pd.DataFrame) -> pd.DataFrame:
        """Return predictions only for the most recent date in news_df."""
        preds = self.predict(news_df)
        if preds.empty:
            return preds
        latest_date = preds["date"].max()
        return preds[preds["date"] == latest_date].reset_index(drop=True)
