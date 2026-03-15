"""
sentiment_engine/pipeline.py
==============================
Top-level orchestrator for the News-Sentiment Prediction Engine.

Two entry points
----------------
SentimentPipeline.train()
    Load all news → clean → score → aggregate → build dataset →
    train model → evaluate → export metrics & snapshot

SentimentPipeline.predict()
    Load recent news → clean → score → aggregate →
    predict → export predictions & snapshot

Usage examples
--------------
    from sentiment_engine.pipeline import SentimentPipeline

    pipe = SentimentPipeline()

    # Full training run:
    pipe.train()

    # Inference on new headlines:
    pipe.predict()

    # Or combine:
    pipe.run()
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from sentiment_engine.aggregate_features import add_rolling_features, aggregate_daily
from sentiment_engine.config import (
    DASHBOARD_DATA_DIR,
    MODEL_DIR,
    NEWS_RAW_DIR,
    TICKERS,
    TEST_START,
    TRAIN_END,
    TRAIN_START,
)
from sentiment_engine.data_loader import load_news
from sentiment_engine.dataset_builder import (
    build_dataset,
    load_price_targets,
    time_split,
)
from sentiment_engine.export_results import (
    export_metrics,
    export_predictions,
    export_snapshot,
)
from sentiment_engine.predict_sentiment import SentimentPredictor
from sentiment_engine.sentiment_features import score_headlines
from sentiment_engine.train_sentiment_model import (
    SentimentModelTrainer,
    prepare_matrices,
)
from shared.logger import get_logger
from shared.paths import PATHS

logger = get_logger(__name__)


class SentimentPipeline:
    """Orchestrates the full sentiment engine workflow."""

    def __init__(
        self,
        news_dir: Path | None = None,
        model_path: Path | None = None,
        use_lgbm: bool = True,
    ) -> None:
        self.news_dir   = Path(news_dir   or NEWS_RAW_DIR)
        self.model_path = Path(model_path or (MODEL_DIR / "sentiment_model.pkl"))
        self.use_lgbm   = use_lgbm
        PATHS.ensure_dirs()

    # ── Train ──────────────────────────────────────────────────────────────────

    def train(self) -> dict:
        """End-to-end training pipeline.  Returns metrics dict."""
        logger.info("=== Sentiment Engine: TRAIN ===")

        # 1. Load & validate news
        logger.info("Loading news data from %s …", self.news_dir)
        news_df = load_news(
            news_dir=self.news_dir,
            tickers=TICKERS,
            start_date=TRAIN_START,
            end_date=TRAIN_END,
        )
        if news_df.empty:
            logger.warning("No training news found. Aborting train().")
            return {}

        logger.info("Loaded %d headlines for training.", len(news_df))

        # 2. Score headlines
        scored = score_headlines(news_df)

        # 3. Aggregate to daily features
        agg = aggregate_daily(scored)
        agg = add_rolling_features(agg)

        # 4. Build labelled dataset
        price_targets = load_price_targets(tickers=TICKERS)
        dataset       = build_dataset(agg, price_targets=price_targets)

        train_df, test_df = time_split(dataset)
        if train_df.empty:
            logger.warning("Training split is empty. Aborting train().")
            return {}

        X_train, y_train = prepare_matrices(train_df)
        X_test,  y_test  = prepare_matrices(test_df)

        logger.info(
            "Dataset: train=%d rows, test=%d rows", len(train_df), len(test_df)
        )

        # 5. Train
        trainer = SentimentModelTrainer(use_lgbm=self.use_lgbm)
        model   = trainer.train(X_train, y_train)

        # 6. Evaluate
        metrics: dict = {}
        if not test_df.empty:
            metrics = trainer.evaluate(model, X_test, y_test)

        # 7. Save model
        trainer.save(model, self.model_path)

        # 8. Export metrics & feature snapshot
        export_metrics(metrics, n_train=len(train_df), n_test=len(test_df))
        export_snapshot(agg)

        logger.info("=== TRAIN complete. Metrics: %s ===", metrics)
        return metrics

    # ── Predict ───────────────────────────────────────────────────────────────

    def predict(self, start_date: str | None = None) -> pd.DataFrame:
        """Inference pipeline.  Returns predictions DataFrame."""
        logger.info("=== Sentiment Engine: PREDICT ===")

        # Default to TEST_START so we score all post-training news
        start = start_date or TEST_START

        logger.info("Loading inference news from %s (start=%s) …", self.news_dir, start)
        news_df = load_news(
            news_dir=self.news_dir,
            tickers=TICKERS,
            start_date=start,
        )
        if news_df.empty:
            logger.warning("No recent news found. Predictions will be empty.")
            return pd.DataFrame()

        logger.info("Loaded %d recent headlines.", len(news_df))

        predictor = SentimentPredictor(model_path=self.model_path)
        preds = predictor.predict_latest(news_df)

        # Export predictions + feature snapshot of inference features
        export_predictions(preds)

        # Build aggregated features for snapshot
        scored = score_headlines(news_df)
        agg    = aggregate_daily(scored)
        agg    = add_rolling_features(agg)
        export_snapshot(agg)

        logger.info("=== PREDICT complete. %d predictions exported. ===", len(preds))
        return preds

    # ── Combined run ──────────────────────────────────────────────────────────

    def run(self) -> dict:
        """Train then predict in one call.  Returns metrics dict."""
        metrics = self.train()
        self.predict()
        return metrics
