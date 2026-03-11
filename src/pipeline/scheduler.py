"""
Scheduler module.

Runs the prediction pipeline every weekday at 18:30 (local time, after
NYSE close + data propagation delay) and retrains the model every Sunday
at 02:00.

Start with:
  python -m src.pipeline.scheduler
"""

import logging

import schedule

from src.pipeline.runner import Pipeline, setup_logging

setup_logging()
logger = logging.getLogger(__name__)


def _run_daily_prediction() -> None:
    logger.info("Scheduler: starting daily prediction job")
    try:
        pipeline = Pipeline()
        preds = pipeline.run_prediction()
        logger.info("Scheduler: predictions complete – %d tickers scored", len(preds))
    except Exception:
        logger.exception("Scheduler: daily prediction job failed")


def _run_weekly_training() -> None:
    logger.info("Scheduler: starting weekly retraining job")
    try:
        pipeline = Pipeline()
        metrics = pipeline.run_training()
        logger.info("Scheduler: retraining complete – %s", metrics)
    except Exception:
        logger.exception("Scheduler: weekly retraining job failed")


# ── Schedule configuration ──────────────────────────────────────────────────

for _day in ("monday", "tuesday", "wednesday", "thursday", "friday"):
    getattr(schedule.every(), _day).at("18:30").do(_run_daily_prediction)

schedule.every().sunday.at("02:00").do(_run_weekly_training)

# ── Entry point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import time

    logger.info("Scheduler started – waiting for jobs …")
    logger.info("Next run: %s", schedule.next_run())
    while True:
        schedule.run_pending()
        time.sleep(30)
