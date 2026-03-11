"""
scheduler.py – Production scheduled pipeline for the stock prediction engine.

Schedule
--------
  Daily (weekdays, 18:30 local time)
    1. Download latest OHLCV data for the configured universe.
    2. Run feature engineering.
    3. Generate next-day directional predictions.
    4. Save predictions to  predictions/predictions_YYYY-MM-DD.csv

  Weekly (Sunday, 02:00 local time)
    1. Download full training history.
    2. Run feature engineering + dataset build.
    3. Retrain LightGBM model.
    4. Evaluate on held-out test window.
    5. Save model artifact + metrics.

Outputs
-------
  models/     artifacts/lgbm_model.joblib
              artifacts/metrics.json
              artifacts/feature_importance.csv
  predictions predictions/predictions_YYYY-MM-DD.csv
  logs        logs/scheduler_YYYY-MM-DD.log

Usage
-----
  # Run the scheduler as a long-lived process (blocking)
  python -m stock_prediction_engine.scheduler

  # One-shot manual runs (non-blocking, useful for CI/CD or testing)
  python -m stock_prediction_engine.scheduler --run-now daily
  python -m stock_prediction_engine.scheduler --run-now retrain

  # Show next scheduled job times and exit
  python -m stock_prediction_engine.scheduler --status
"""

import argparse
import json
import logging
import signal
import sys
import time
import traceback
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

import pandas as pd
import schedule

from stock_prediction_engine import config
from stock_prediction_engine import monitor
from stock_prediction_engine.data_loader import DataLoader
from stock_prediction_engine.dataset_builder import DatasetBuilder
from stock_prediction_engine.evaluate import save_metrics
from stock_prediction_engine.predict import Predictor
from stock_prediction_engine.train_model import (
    feature_importance,
    load_model,
    save_model,
    train,
)

# ── Logging setup ─────────────────────────────────────────────────────────────


def _setup_logging() -> None:
    """Configure rotating file + console logging.  Called once at startup."""
    config.LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_file = config.LOGS_DIR / f"scheduler_{date.today().isoformat()}.log"

    fmt = "%(asctime)s [%(levelname)-8s] %(name)s – %(message)s"

    # Root logger
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S"))
    root.addHandler(ch)

    # Daily file handler (one file per calendar day)
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(logging.Formatter(fmt, datefmt="%Y-%m-%d %H:%M:%S"))
    root.addHandler(fh)

    # Suppress noisy third-party loggers
    for noisy in ("yfinance", "urllib3", "peewee"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _separator(label: str) -> None:
    logger.info("=" * 60)
    logger.info("  %s", label)
    logger.info("=" * 60)


def _save_predictions(preds: pd.DataFrame) -> Path:
    """Write predictions CSV to config.PREDICTIONS_DIR."""
    config.PREDICTIONS_DIR.mkdir(parents=True, exist_ok=True)
    out = config.PREDICTIONS_DIR / f"predictions_{date.today().isoformat()}.csv"
    preds.to_csv(out, index=False)
    logger.info("Predictions saved → %s  (%d rows)", out, len(preds))
    return out


def _save_feature_importance(model, feature_cols: list[str]) -> Path:
    imp = feature_importance(model, feature_cols)
    out = config.MODELS_DIR / "feature_importance.csv"
    imp.to_csv(out, index=False)
    logger.info("Feature importance saved → %s", out)
    return out


# ── Job: daily prediction ─────────────────────────────────────────────────────


def job_daily_predict() -> None:
    """Download the latest window, score every ticker, save predictions CSV."""
    _separator("DAILY PREDICTION JOB START")
    start_ts = time.perf_counter()

    try:
        # ── 1. Load the current model ────────────────────────────────────────
        model = load_model()

        # ── 2. Ingest latest data ────────────────────────────────────────────
        end_date   = date.today().isoformat()
        start_date = (date.today() - timedelta(days=config.PREDICT_LOOKBACK_DAYS)).isoformat()

        logger.info("Downloading %d tickers (%s → %s) …",
                    len(config.TICKERS), start_date, end_date)
        loader     = DataLoader(cache_dir=str(config.MODELS_DIR / "raw_cache"))
        ticker_dfs = loader.fetch(config.TICKERS, start_date, end_date)

        if not ticker_dfs:
            logger.error("No data downloaded – aborting daily prediction job.")
            return

        # ── 3. Generate predictions ──────────────────────────────────────────
        predictor = Predictor(model=model)
        preds = predictor.predict_latest(ticker_dfs)

        if preds.empty:
            logger.warning("No predictions generated.")
        else:
            _save_predictions(preds)
            logger.info("Top predictions:\n%s", preds.head(5).to_string(index=False))

            # ── Monitoring ───────────────────────────────────────────────────
            run_dt = date.today().isoformat()
            monitor.log_predictions(preds, run_dt)
            monitor.log_feature_stats(ticker_dfs, run_dt)
            monitor.check_feature_drift(run_dt)
            monitor.update_accuracy_from_files(ticker_dfs)
            monitor.build_dashboard(run_dt)

        elapsed = time.perf_counter() - start_ts
        monitor.log_pipeline_run("daily_predict", "success", elapsed)
        logger.info("Daily prediction job completed in %.1f s", elapsed)

    except Exception:
        elapsed = time.perf_counter() - start_ts
        err = traceback.format_exc()
        monitor.log_pipeline_run(
            "daily_predict", "failed", elapsed,
            error_msg=err.splitlines()[-1][:200],
        )
        logger.error("Daily prediction job FAILED:\n%s", err)

    _separator("DAILY PREDICTION JOB END")


# ── Job: weekly retrain ───────────────────────────────────────────────────────


def job_weekly_retrain() -> None:
    """Full retrain: ingest history → features → train → evaluate → save."""
    _separator("WEEKLY RETRAIN JOB START")
    start_ts = time.perf_counter()

    try:
        loader  = DataLoader(cache_dir=str(config.MODELS_DIR / "raw_cache"))
        builder = DatasetBuilder()

        # ── 1. Ingest full training history ──────────────────────────────────
        end_date = date.today().isoformat()
        logger.info("Downloading %d tickers (%s → %s) …",
                    len(config.TICKERS), config.TRAIN_START, end_date)
        ticker_dfs = loader.fetch(config.TICKERS, config.TRAIN_START, end_date)

        if not ticker_dfs:
            logger.error("No data downloaded – aborting retrain job.")
            return

        # ── 2. Build dataset ─────────────────────────────────────────────────
        logger.info("Building feature dataset …")
        dataset      = builder.build(ticker_dfs)
        feature_cols = [c for c in dataset.columns if c not in ("target", "ticker")]
        train_df, test_df = builder.split(dataset, test_start=config.TEST_START)

        X_tr, y_tr = builder.get_X_y(train_df, feature_cols)
        X_te, y_te = builder.get_X_y(test_df,  feature_cols)

        logger.info("Train set: %d rows  |  Test set: %d rows  |  Features: %d",
                    len(X_tr), len(X_te), len(feature_cols))

        # ── 3. Train ─────────────────────────────────────────────────────────
        logger.info("Training LightGBM model …")
        model = train(X_tr, y_tr)
        save_model(model)

        # Save training-set feature distribution as drift baseline
        monitor.save_feature_baseline(X_tr)

        # ── 4. Evaluate ──────────────────────────────────────────────────────
        from stock_prediction_engine.evaluate import compute_metrics, print_report  # local
        metrics = compute_metrics(model, X_te, y_te)
        print_report(y_te, model.predict(X_te))
        save_metrics(metrics)

        logger.info("Retrain metrics: %s", metrics)

        # ── 5. Feature importance ─────────────────────────────────────────────
        _save_feature_importance(model, feature_cols)

        elapsed = time.perf_counter() - start_ts
        monitor.log_pipeline_run("weekly_retrain", "success", elapsed)
        logger.info("Weekly retrain job completed in %.1f s", elapsed)

    except Exception:
        elapsed = time.perf_counter() - start_ts
        err = traceback.format_exc()
        monitor.log_pipeline_run(
            "weekly_retrain", "failed", elapsed,
            error_msg=err.splitlines()[-1][:200],
        )
        logger.error("Weekly retrain job FAILED:\n%s", err)

    _separator("WEEKLY RETRAIN JOB END")


# ── Scheduler wiring ──────────────────────────────────────────────────────────

# Map weekday index → schedule attribute name
_DOW_MAP = {0: "monday", 1: "tuesday", 2: "wednesday",
            3: "thursday", 4: "friday", 5: "saturday", 6: "sunday"}


def _register_jobs() -> None:
    """Register all jobs with the schedule library."""
    # Daily prediction – every weekday at configured time
    for day in ("monday", "tuesday", "wednesday", "thursday", "friday"):
        getattr(schedule.every(), day).at(config.SCHEDULE_DAILY_TIME).do(job_daily_predict)

    # Weekly retrain – configured day-of-week + time
    retrain_day = _DOW_MAP[config.SCHEDULE_RETRAIN_DOW]
    getattr(schedule.every(), retrain_day).at(config.SCHEDULE_RETRAIN_TIME).do(job_weekly_retrain)

    logger.info(
        "Scheduled  daily prediction  → weekdays at %s",
        config.SCHEDULE_DAILY_TIME,
    )
    logger.info(
        "Scheduled  weekly retrain    → %s at %s",
        retrain_day.capitalize(),
        config.SCHEDULE_RETRAIN_TIME,
    )


def _print_status() -> None:
    """Print all registered jobs and their next run times."""
    _register_jobs()
    print("\nScheduled jobs:")
    print(f"  {'Job':<35}  Next run")
    print("  " + "─" * 55)
    for job in schedule.jobs:
        print(f"  {str(job.job_func):<35}  {job.next_run}")
    print()


# ── Graceful shutdown ─────────────────────────────────────────────────────────


def _install_signal_handlers() -> None:
    """Exit cleanly on SIGINT (Ctrl-C) and SIGTERM."""
    def _handler(signum, _frame):
        logger.info("Received signal %d – shutting down scheduler.", signum)
        sys.exit(0)

    signal.signal(signal.SIGINT,  _handler)
    signal.signal(signal.SIGTERM, _handler)


# ── Entry point ───────────────────────────────────────────────────────────────


def main(argv: Optional[list[str]] = None) -> int:
    _setup_logging()

    parser = argparse.ArgumentParser(
        prog="stock-prediction-scheduler",
        description="Scheduled stock prediction pipeline",
    )
    parser.add_argument(
        "--run-now",
        choices=["daily", "retrain"],
        help="Execute one job immediately then exit (for manual runs / CI).",
    )
    parser.add_argument(
        "--status",
        action="store_true",
        help="Print next scheduled run times and exit.",
    )
    args = parser.parse_args(argv)

    # ── One-shot manual mode ──────────────────────────────────────────────────
    if args.run_now == "daily":
        job_daily_predict()
        return 0

    if args.run_now == "retrain":
        job_weekly_retrain()
        return 0

    # ── Status / inspection mode ──────────────────────────────────────────────
    if args.status:
        _print_status()
        return 0

    # ── Long-running scheduler mode ───────────────────────────────────────────
    _install_signal_handlers()
    _register_jobs()

    _separator("SCHEDULER STARTED")
    logger.info("Output directories:")
    logger.info("  models      → %s", config.MODELS_DIR)
    logger.info("  predictions → %s", config.PREDICTIONS_DIR)
    logger.info("  logs        → %s", config.LOGS_DIR)
    logger.info("Next job:  %s", schedule.next_run())
    logger.info("Waiting for scheduled jobs (Ctrl-C to stop) …")

    while True:
        schedule.run_pending()
        time.sleep(30)       # check every 30 seconds


if __name__ == "__main__":
    sys.exit(main())
