"""
Pipeline orchestration module.

Pipeline.run_training()   – ingest → features → train → evaluate
Pipeline.run_prediction() – load model → ingest latest → predict → save

Usage
-----
  from src.pipeline.runner import Pipeline
  p = Pipeline()
  p.run_training()
  p.run_prediction()
"""

import logging
from datetime import date, timedelta
from pathlib import Path

import yaml

from src.evaluation.evaluator import Evaluator
from src.features.engineer import FeatureEngineer
from src.ingestion.fetcher import DataFetcher
from src.models.predictor import Predictor
from src.models.trainer import ModelTrainer

try:
    from stock_prediction_engine import dashboard_export as _dash_export
except ImportError:
    _dash_export = None

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_TICKER_FILE = Path(__file__).resolve().parent.parent.parent / "stock_prediction_list.txt"


def load_config(path: str = "config/settings.yaml") -> dict:
    with open(path) as fh:
        cfg = yaml.safe_load(fh)
    # Override tickers from stock_prediction_list.txt when present
    if _TICKER_FILE.exists():
        tickers = [
            line.strip().upper()
            for line in _TICKER_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if tickers:
            cfg["universe"]["tickers"] = tickers
    return cfg


def setup_logging(log_path: str = "logs") -> None:
    Path(log_path).mkdir(parents=True, exist_ok=True)
    log_file = Path(log_path) / f"pipeline_{date.today().isoformat()}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s – %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class Pipeline:
    """Top-level orchestrator for training and prediction runs."""

    def __init__(self, config_path: str = "config/settings.yaml") -> None:
        self.config = load_config(config_path)
        setup_logging(self.config["pipeline"]["log_path"])

        self.fetcher = DataFetcher(self.config["data"]["raw_path"])
        self.engineer = FeatureEngineer(self.config["features"])
        self.trainer = ModelTrainer(self.config["model"])
        self.feature_cols = self.engineer.get_feature_columns()

    # ------------------------------------------------------------------
    # Training run
    # ------------------------------------------------------------------

    def run_training(self) -> dict:
        """Full training run: ingest → features → train → evaluate.

        Returns the evaluation metrics dict.
        """
        logger.info("=" * 60)
        logger.info("TRAINING PIPELINE START")
        logger.info("=" * 60)

        cfg = self.config
        tickers: list[str] = cfg["universe"]["tickers"]

        # 1 ── Ingest ---------------------------------------------------
        logger.info("[1/4] Data ingestion")
        raw_data = self.fetcher.fetch_universe(
            tickers,
            start=cfg["model"]["train_start"],
            end=date.today().isoformat(),
        )
        if not raw_data:
            raise RuntimeError("Data ingestion returned no results. Check network / tickers.")

        # 2 ── Features ------------------------------------------------
        logger.info("[2/4] Feature engineering")
        features = self.engineer.build_universe_features(raw_data)

        # 3 ── Train ---------------------------------------------------
        logger.info("[3/4] Model training")
        X_train, y_train = self.trainer.build_training_dataset(
            features,
            self.feature_cols,
            cfg["model"]["train_start"],
            cfg["model"]["train_end"],
        )
        self.trainer.train(X_train, y_train)
        self.trainer.save()

        # 4 ── Evaluate ------------------------------------------------
        logger.info("[4/4] Evaluation")
        evaluator = Evaluator(self.trainer.model, self.feature_cols)
        metrics = evaluator.evaluate(
            features,
            cfg["model"]["test_start"],
            date.today().isoformat(),
        )
        evaluator.save_metrics(metrics, path=f"{cfg['pipeline']['log_path']}/metrics.json")

        if _dash_export:
            _dash_export.export_metrics(metrics)

        logger.info("TRAINING PIPELINE COMPLETE")
        return metrics

    # ------------------------------------------------------------------
    # Prediction run
    # ------------------------------------------------------------------

    def run_prediction(self) -> "pd.DataFrame":  # noqa: F821
        """Daily prediction run: load model → ingest latest → predict.

        Returns the predictions DataFrame.
        """
        import pandas as pd  # local import keeps startup fast when not needed

        logger.info("=" * 60)
        logger.info("PREDICTION PIPELINE START")
        logger.info("=" * 60)

        cfg = self.config
        tickers: list[str] = cfg["universe"]["tickers"]

        # Load saved model
        self.trainer.load()

        # Ingest the last ~150 calendar days (covers 100+ trading days,
        # enough to compute all rolling features including the 50-day MA)
        start = (date.today() - timedelta(days=150)).isoformat()
        raw_data = self.fetcher.fetch_universe(
            tickers, start=start, end=date.today().isoformat()
        )

        features = self.engineer.build_universe_features(raw_data)

        predictor = Predictor(
            self.trainer.model,
            self.feature_cols,
            cfg["data"]["predictions_path"],
        )
        preds = predictor.predict_latest(features)
        predictor.save_predictions(preds)

        if _dash_export:
            _dash_export.export_predictions(preds)

        logger.info("PREDICTION PIPELINE COMPLETE")
        return preds
