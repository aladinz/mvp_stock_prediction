"""Persist scored opportunities and settle hypothetical future-open outcomes."""

import csv
import io
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars
import pandas as pd

from stock_prediction_engine.config import BACKTEST_TRANSACTION_COST

US_EXCHANGES = {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS"}


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS opportunities (
            id INTEGER PRIMARY KEY,
            recorded_at TEXT NOT NULL, ticker TEXT NOT NULL, as_of TEXT NOT NULL,
            horizon INTEGER NOT NULL, sector TEXT, exchange TEXT, regime TEXT NOT NULL,
            score REAL, classification TEXT, sentiment REAL, news_count INTEGER,
            model_score REAL, details TEXT NOT NULL, transaction_cost REAL,
            outcome_status TEXT NOT NULL, entry_date TEXT, exit_date TEXT,
            entry_price REAL, exit_price REAL, gross_return REAL, net_return REAL,
            action TEXT NOT NULL DEFAULT 'undecided'
        )
    """)
    columns = {row["name"] for row in db.execute("PRAGMA table_info(opportunities)")}
    if not {"transaction_cost", "action"}.issubset(columns):
        db.execute("BEGIN IMMEDIATE")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(opportunities)")}
        if "transaction_cost" not in columns:
            db.execute("ALTER TABLE opportunities ADD COLUMN transaction_cost REAL")
        if "action" not in columns:
            db.execute("ALTER TABLE opportunities ADD COLUMN action TEXT NOT NULL DEFAULT 'undecided'")
        db.commit()
    return db


def save_snapshot(path: Path, candidate: dict) -> int:
    """Save a timestamped snapshot without altering existing evaluation history."""
    meta = candidate["metadata"]
    score = candidate["trade_score"]
    sentiment = candidate["sentiment"]
    status = "pending" if meta.get("exchange") in US_EXCHANGES else "unsupported exchange"
    with closing(_connect(path)) as db, db:
        cursor = db.execute("""
            INSERT INTO opportunities
            (recorded_at, ticker, as_of, horizon, sector, exchange, regime,
             score, classification, sentiment, news_count, model_score, details, outcome_status, transaction_cost)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            candidate["recorded_at"], candidate["ticker"], candidate["as_of"],
            candidate["horizon"], meta.get("sector"), meta.get("exchange"),
            candidate["market"]["regime"], score["score"] if score else None,
            score["classification"] if score else None, sentiment.get("score"),
            sentiment.get("headline_count"), candidate["model_score"],
            json.dumps(candidate, allow_nan=False), status, BACKTEST_TRANSACTION_COST,
        ))
        return int(cursor.lastrowid)


def settle_pending(path: Path, ticker: str, prices: pd.DataFrame, now: datetime | None = None) -> None:
    """Settle only after the actual future entry and exit session opens exist."""
    if not path.exists():
        return
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("Outcome calculation requires a timezone-aware timestamp.")
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError("Outcome prices must have unique, ordered dates.")
    with closing(_connect(path)) as db, db:
        rows = db.execute(
            "SELECT id, recorded_at, as_of, horizon, transaction_cost FROM opportunities "
            "WHERE ticker = ? AND outcome_status IN ('pending', 'price unavailable')", (ticker,),
        ).fetchall()
        for row in rows:
            if row["transaction_cost"] is None:
                db.execute("UPDATE opportunities SET outcome_status = 'transaction cost unavailable' WHERE id = ?", (row["id"],))
                continue
            recorded = pd.Timestamp(row["recorded_at"])
            if recorded.tzinfo is None:
                raise ValueError("Stored opportunity timestamp has no timezone.")
            start = (recorded - timedelta(days=5)).date().isoformat()
            end = (recorded + timedelta(days=90)).date().isoformat()
            calendar = exchange_calendars.get_calendar("XNYS", start=start, end=end)
            sessions = calendar.schedule
            sessions = sessions[(sessions["open"] > recorded) & (sessions.index >= pd.Timestamp(row["as_of"]))]
            horizon = row["horizon"]
            if len(sessions) <= horizon:
                raise ValueError("Exchange calendar does not cover the outcome horizon.")
            entry, exit_ = sessions.iloc[0], sessions.iloc[horizon]
            if pd.Timestamp(now) < exit_["open"]:
                continue
            entry_date = sessions.index[0].date().isoformat()
            exit_date = sessions.index[horizon].date().isoformat()
            date_index = prices.index.strftime("%Y-%m-%d")
            if entry_date not in date_index or exit_date not in date_index:
                db.execute(
                    "UPDATE opportunities SET outcome_status = 'price unavailable' WHERE id = ?",
                    (row["id"],),
                )
                continue
            entry_price = float(prices.loc[date_index == entry_date, "open"].iloc[0])
            exit_price = float(prices.loc[date_index == exit_date, "open"].iloc[0])
            if not (0 < entry_price < float("inf") and 0 < exit_price < float("inf")):
                raise ValueError(f"Invalid opening prices for {ticker} outcome.")
            gross = exit_price / entry_price - 1
            net = (1 + gross) * (1 - row["transaction_cost"]) ** 2 - 1
            db.execute("""
                UPDATE opportunities SET outcome_status = 'completed', entry_date = ?,
                exit_date = ?, entry_price = ?, exit_price = ?, gross_return = ?, net_return = ?
                WHERE id = ?
            """, (entry_date, exit_date, entry_price, exit_price, gross, net, row["id"]))


def read_history(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with closing(_connect(path)) as db:
        rows = db.execute("""
            SELECT id, recorded_at, ticker, as_of, horizon, sector, exchange, regime,
                   score, classification, sentiment, news_count, model_score, outcome_status,
                   entry_date, exit_date, entry_price, exit_price, gross_return, net_return, transaction_cost, action, details
            FROM opportunities ORDER BY id DESC
        """).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        details = json.loads(item.pop("details"))
        factors = details.get("factors", {})
        item.update(trend_score=factors.get("trend_score"), rs_spy=factors.get("rs_spy"), rs_qqq=factors.get("rs_qqq"))
        result.append(item)
    return result


def set_snapshot_action(path: Path, snapshot_id: int, action: str) -> None:
    if type(snapshot_id) is not int or snapshot_id < 1 or action not in ("entered", "missed", "undecided"):
        raise ValueError("A valid snapshot and action are required.")
    if not path.exists():
        raise ValueError("Snapshot not found.")
    with closing(_connect(path)) as db, db:
        cursor = db.execute("UPDATE opportunities SET action = ? WHERE id = ?", (action, snapshot_id))
        if cursor.rowcount != 1:
            raise ValueError("Snapshot not found.")


def summarize_history(rows: list[dict]) -> dict:
    """Summarize hypothetical completed snapshots, not a portfolio backtest."""
    completed = [row for row in rows if row["net_return"] is not None and row["score"] is not None]
    returns = [row["net_return"] for row in completed]
    gains = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]

    def groups(key: str) -> list[dict]:
        values = sorted({row[key] or "Unknown" for row in completed})
        result = []
        for value in values:
            group = [row["net_return"] for row in completed if (row[key] or "Unknown") == value]
            result.append({
                key: value, "samples": len(group), "average_return": sum(group) / len(group),
                "win_rate": sum(item > 0 for item in group) / len(group),
            })
        return result

    return {
        "samples": len(completed),
        "profit_factor": sum(gains) / -sum(losses) if losses else None,
        "average_gain": sum(gains) / len(gains) if gains else None,
        "average_loss": sum(losses) / len(losses) if losses else None,
        "expected_value": sum(returns) / len(returns) if returns else None,
        "win_rate": len(gains) / len(returns) if returns else None,
        "average_holding_period": sum(row["horizon"] for row in completed) / len(completed) if completed else None,
        "sharpe_ratio": None, "max_drawdown": None,
        "sectors": groups("sector"), "regimes": groups("regime"), "score_buckets": groups("classification"),
        "best": sorted(completed, key=lambda row: row["net_return"], reverse=True)[:5],
        "worst": sorted(completed, key=lambda row: row["net_return"])[:5],
        "missed": [row for row in rows if row.get("action") == "missed"
                   and row["score"] is not None and row["score"] >= 80][:5],
    }


def export_history(rows: list[dict]) -> str:
    """Export snapshots and outcomes for grouping by score, sector and regime."""
    columns = [
        "id", "recorded_at", "ticker", "as_of", "horizon", "sector", "exchange",
        "regime", "score", "classification", "trend_score", "rs_spy", "rs_qqq", "sentiment", "news_count", "model_score",
        "outcome_status", "entry_date", "exit_date", "entry_price", "exit_price",
        "gross_return", "net_return", "transaction_cost", "action",
    ]
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        safe = {
            key: "'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r"))
            else value
            for key, value in row.items()
        }
        writer.writerow(safe)
    return output.getvalue()
