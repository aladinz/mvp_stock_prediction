"""Persistent holdout evaluation history for interactive forecasts."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def save_evaluation(path: Path, forecast: dict) -> None:
    """Atomically save all horizon evaluations from one completed forecast."""
    path.parent.mkdir(parents=True, exist_ok=True)
    recorded_at = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS evaluations (
                id INTEGER PRIMARY KEY,
                recorded_at TEXT NOT NULL,
                ticker TEXT NOT NULL,
                as_of TEXT NOT NULL,
                horizon INTEGER NOT NULL,
                model TEXT NOT NULL,
                training_samples INTEGER NOT NULL,
                holdout_start TEXT NOT NULL,
                holdout_end TEXT NOT NULL,
                outcome_end TEXT NOT NULL,
                accuracy REAL NOT NULL,
                precision REAL,
                recall REAL,
                f1 REAL,
                auc_roc REAL,
                samples INTEGER NOT NULL
            )
        """)
        db.executemany("""
            INSERT INTO evaluations
            (recorded_at, ticker, as_of, horizon, model, training_samples, holdout_start, holdout_end,
             outcome_end, accuracy, precision, recall, f1, auc_roc, samples)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, [
            (
                recorded_at, forecast["ticker"], forecast["as_of"], row["trading_days"],
                row["model"], row["holdout_training_samples"],
                row["holdout_start"], row["holdout_end"], row["holdout_outcome_end"],
                row["holdout_accuracy"], row["holdout_precision"], row["holdout_recall"],
                row["holdout_f1"], row["holdout_auc_roc"], row["holdout_samples"],
            )
            for row in forecast["forecasts"]
        ])


def load_evaluations(
    path: Path, ticker: str = "", horizon: int | None = None,
    offset: int = 0, limit: int = 50,
) -> dict:
    """Read a page of history, newest first, optionally filtered by ticker and horizon."""
    if not path.exists():
        return {"rows": [], "has_more": False}
    conditions = []
    params: list = []
    if ticker:
        conditions.append("ticker = ?")
        params.append(ticker)
    if horizon is not None:
        conditions.append("horizon = ?")
        params.append(horizon)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT recorded_at, ticker, as_of, horizon, model, training_samples, holdout_start, holdout_end, "
            "outcome_end, accuracy, precision, recall, f1, auc_roc, samples "
            "FROM evaluations" + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
            [*params, limit + 1, offset],
        ).fetchall()
    return {"rows": [dict(row) for row in rows[:limit]], "has_more": len(rows) > limit}
