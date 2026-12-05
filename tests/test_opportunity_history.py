from datetime import datetime, timezone
import sqlite3

import pandas as pd
import pytest

from src.opportunities.history import export_history, read_history, save_snapshot, set_snapshot_action, settle_pending, summarize_history
from src.opportunities import history


def candidate(exchange="NMS"):
    return {
        "recorded_at": "2026-12-05T16:00:00+00:00", "ticker": "TEST",
        "as_of": "2026-12-04", "horizon": 5,
        "metadata": {"sector": "Technology", "exchange": exchange},
        "market": {"regime": "BULL"},
        "trade_score": {"score": 82, "classification": "High Conviction"},
        "sentiment": {"score": 0.2, "headline_count": 3},
        "model_score": 0.6,
    }


def test_snapshot_matures_only_after_five_future_sessions(tmp_path):
    path = tmp_path / "history.sqlite"
    save_snapshot(path, candidate())
    dates = pd.to_datetime(["2026-12-07", "2026-12-08", "2026-12-09",
                            "2026-12-10", "2026-12-11", "2026-12-14"])
    prices = pd.DataFrame({"open": [100, 101, 102, 103, 104, 110]}, index=dates)
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 14, 29, tzinfo=timezone.utc))
    assert read_history(path)[0]["outcome_status"] == "pending"
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 14, 31, tzinfo=timezone.utc))
    row = read_history(path)[0]
    assert (row["entry_date"], row["exit_date"]) == ("2026-12-07", "2026-12-14")
    assert row["gross_return"] == pytest.approx(0.1)
    assert row["net_return"] == pytest.approx(1.1 * 0.999**2 - 1)
    assert row["outcome_status"] == "completed"
    assert "Technology,NMS,BULL,82.0,High Conviction" in export_history([row])


def test_missing_prices_and_unsupported_exchange_are_not_guessed(tmp_path):
    path = tmp_path / "history.sqlite"
    save_snapshot(path, candidate("NMS"))
    save_snapshot(path, candidate("OTHER"))
    dates = pd.to_datetime(["2026-12-07", "2026-12-11"])
    prices = pd.DataFrame({"open": [100, 110]}, index=dates)
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
    rows = read_history(path)
    assert rows[0]["outcome_status"] == "unsupported exchange"
    assert rows[1]["outcome_status"] == "price unavailable"
    assert all(row["net_return"] is None for row in rows)


def test_transaction_cost_is_fixed_when_snapshot_is_saved(monkeypatch, tmp_path):
    path = tmp_path / "history.sqlite"
    monkeypatch.setattr(history, "BACKTEST_TRANSACTION_COST", 0.01)
    save_snapshot(path, candidate())
    monkeypatch.setattr(history, "BACKTEST_TRANSACTION_COST", 0.05)
    prices = pd.DataFrame({"open": [100, 110]}, index=pd.to_datetime(["2026-12-07", "2026-12-14"]))
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
    row = read_history(path)[0]
    assert row["transaction_cost"] == 0.01
    assert row["net_return"] == pytest.approx(1.1 * 0.99**2 - 1)


def test_preopen_entry_skips_holidays(tmp_path):
    path = tmp_path / "history.sqlite"
    signal = candidate()
    signal.update(recorded_at="2026-12-24T13:00:00+00:00", as_of="2026-12-23")
    save_snapshot(path, signal)
    prices = pd.DataFrame({"open": [100, 110]}, index=pd.to_datetime(["2026-12-24", "2027-01-04"]))
    settle_pending(path, "TEST", prices, datetime(2027, 1, 4, 15, tzinfo=timezone.utc))
    row = read_history(path)[0]
    assert (row["entry_date"], row["exit_date"]) == ("2026-12-24", "2027-01-04")


def test_intraday_snapshot_uses_next_open(tmp_path):
    path = tmp_path / "history.sqlite"
    signal = candidate()
    signal.update(recorded_at="2026-12-07T15:00:00+00:00", as_of="2026-12-07")
    save_snapshot(path, signal)
    prices = pd.DataFrame({"open": [100, 110]}, index=pd.to_datetime(["2026-12-08", "2026-12-15"]))
    settle_pending(path, "TEST", prices, datetime(2026, 12, 15, 15, tzinfo=timezone.utc))
    row = read_history(path)[0]
    assert (row["entry_date"], row["exit_date"]) == ("2026-12-08", "2026-12-15")


def test_csv_export_escapes_spreadsheet_formulas():
    assert "'=danger" in export_history([{"sector": "=danger"}])


def test_summary_does_not_invent_portfolio_statistics():
    rows = [
        {"net_return": 0.1, "score": 82, "sector": "Tech", "regime": "BULL",
         "classification": "High Conviction", "horizon": 5},
        {"net_return": -0.05, "score": 50, "sector": "Tech", "regime": "BEAR",
         "classification": "No Edge", "horizon": 5},
        {"net_return": None, "score": 90},
    ]
    summary = summarize_history(rows)
    assert summary["samples"] == 2
    assert summary["profit_factor"] == pytest.approx(2)
    assert summary["expected_value"] == pytest.approx(0.025)
    assert summary["win_rate"] == pytest.approx(0.5)
    assert summary["sharpe_ratio"] is None
    assert summary["max_drawdown"] is None
    assert summary["sectors"][0]["samples"] == 2


def test_missed_opportunities_require_explicit_status(tmp_path):
    path = tmp_path / "history.sqlite"
    snapshot_id = save_snapshot(path, candidate())
    set_snapshot_action(path, snapshot_id, "missed")
    assert summarize_history(read_history(path))["missed"][0]["net_return"] is None
    set_snapshot_action(path, snapshot_id, "undecided")
    prices = pd.DataFrame({"open": [100, 110]}, index=pd.to_datetime(["2026-12-07", "2026-12-14"]))
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
    assert summarize_history(read_history(path))["missed"] == []
    set_snapshot_action(path, snapshot_id, "missed")
    assert summarize_history(read_history(path))["missed"][0]["ticker"] == "TEST"
    set_snapshot_action(path, snapshot_id, "entered")
    assert summarize_history(read_history(path))["missed"] == []
    with pytest.raises(ValueError, match="Snapshot not found"):
        set_snapshot_action(path, 999, "missed")


def test_legacy_history_migrates_without_guessing_transaction_cost(tmp_path):
    path = tmp_path / "history.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE opportunities (
            id INTEGER PRIMARY KEY, recorded_at TEXT NOT NULL, ticker TEXT NOT NULL,
            as_of TEXT NOT NULL, horizon INTEGER NOT NULL, sector TEXT, exchange TEXT, regime TEXT NOT NULL,
            score REAL, classification TEXT, sentiment REAL, news_count INTEGER, model_score REAL, details TEXT NOT NULL,
            outcome_status TEXT NOT NULL, entry_date TEXT, exit_date TEXT, entry_price REAL, exit_price REAL,
            gross_return REAL, net_return REAL
        )""")
        db.execute("""INSERT INTO opportunities
            (recorded_at, ticker, as_of, horizon, exchange, regime, details, outcome_status)
            VALUES ('2026-12-05T16:00:00+00:00', 'TEST', '2026-12-04', 5, 'NMS', 'BULL', '{}', 'pending')""")
    rows = read_history(path)
    assert rows[0]["action"] == "undecided"
    assert rows[0]["transaction_cost"] is None
    prices = pd.DataFrame({"open": [100, 110]}, index=pd.to_datetime(["2026-12-07", "2026-12-14"]))
    settle_pending(path, "TEST", prices, datetime(2026, 12, 14, 15, tzinfo=timezone.utc))
    assert read_history(path)[0]["outcome_status"] == "transaction cost unavailable"
