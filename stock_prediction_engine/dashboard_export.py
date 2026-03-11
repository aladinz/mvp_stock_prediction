"""
dashboard_export.py – Write clean, stable CSVs for the browser dashboard.

Three output files (all in config.DASHBOARD_DATA_DIR):

  predictions.csv
    date, ticker, pred_date, direction, prob_up, confidence

  metrics.csv
    date, accuracy, precision, recall, f1, auc_roc, n_samples

  backtest.csv
    date, cumulative_return, annualised_return, annualised_vol,
    sharpe_ratio, max_drawdown, win_rate, total_trades, n_days,
    benchmark_return

  equity_curve.csv  (optional – for the JS chart)
    date, strategy, benchmark

All functions are safe to call even when data is None / empty – they
write the header row so the front-end can always load the file without
a network 404.
"""

import logging
from datetime import date
from pathlib import Path
from typing import Optional

import pandas as pd

from stock_prediction_engine import config

logger = logging.getLogger(__name__)

_DIR: Path = config.DASHBOARD_DATA_DIR

# Canonical column order for each file (drives the CSV header)
_PREDICTIONS_COLS = ["date", "ticker", "pred_date", "direction", "prob_up", "confidence"]
_METRICS_COLS     = ["date", "accuracy", "precision", "recall", "f1", "auc_roc", "n_samples"]
_BACKTEST_COLS    = [
    "date", "cumulative_return", "annualised_return", "annualised_vol",
    "sharpe_ratio", "max_drawdown", "win_rate", "total_trades", "n_days",
    "benchmark_return",
]
_EQUITY_COLS = ["date", "strategy", "benchmark"]


# ── Public API ────────────────────────────────────────────────────────────────


def export_predictions(preds: Optional[pd.DataFrame], run_date: Optional[str] = None) -> Path:
    """Write predictions.csv.

    Parameters
    ----------
    preds    : DataFrame from ``Predictor.predict_latest()``; may be None/empty.
    run_date : ISO date string appended as the ``date`` column value.
    """
    _DIR.mkdir(parents=True, exist_ok=True)
    out = _DIR / "predictions.csv"
    today = run_date or date.today().isoformat()

    if preds is None or preds.empty:
        _write_empty(out, _PREDICTIONS_COLS)
        logger.info("[dashboard] predictions.csv → empty (no predictions)")
        return out

    df = preds.copy()
    df["date"] = today

    # Normalise column names to the canonical schema
    rename = {
        "prob_up":    "prob_up",
        "confidence": "confidence",
    }
    df.rename(columns=rename, inplace=True)

    _write_csv(out, df, _PREDICTIONS_COLS)
    logger.info("[dashboard] predictions.csv → %d rows", len(df))
    return out


def export_metrics(metrics: Optional[dict], run_date: Optional[str] = None) -> Path:
    """Append a metrics record and overwrite metrics.csv with full history.

    Every pipeline run appends one row so the front-end can plot accuracy
    over time.
    """
    _DIR.mkdir(parents=True, exist_ok=True)
    out    = _DIR / "metrics.csv"
    today  = run_date or date.today().isoformat()

    if not metrics:
        if not out.exists():
            _write_empty(out, _METRICS_COLS)
        logger.info("[dashboard] metrics.csv → nothing to write")
        return out

    new_row = {"date": today, **{k: metrics.get(k, "") for k in _METRICS_COLS if k != "date"}}

    # Load existing history and append
    if out.exists():
        try:
            history = pd.read_csv(out)
        except Exception:
            history = pd.DataFrame(columns=_METRICS_COLS)
    else:
        history = pd.DataFrame(columns=_METRICS_COLS)

    updated = pd.concat([history, pd.DataFrame([new_row])], ignore_index=True)
    # Drop duplicate dates (keep last)
    updated = updated.drop_duplicates(subset=["date"], keep="last")
    updated = updated.sort_values("date").reset_index(drop=True)

    _write_csv(out, updated, _METRICS_COLS)
    logger.info("[dashboard] metrics.csv → %d rows total", len(updated))
    return out


def export_backtest(
    backtest_result,
    run_date: Optional[str] = None,
) -> Path:
    """Write backtest.csv from a BacktestResult instance.

    Parameters
    ----------
    backtest_result : ``BacktestResult`` from ``Backtester.run()``,
                      or a plain dict of metrics.  Pass ``None`` to write
                      an empty file.
    """
    _DIR.mkdir(parents=True, exist_ok=True)
    out   = _DIR / "backtest.csv"
    today = run_date or date.today().isoformat()

    if backtest_result is None:
        if not out.exists():
            _write_empty(out, _BACKTEST_COLS)
        logger.info("[dashboard] backtest.csv → nothing to write")
        return out

    # Accept either a BacktestResult dataclass or a plain dict
    if hasattr(backtest_result, "metrics"):
        m  = backtest_result.metrics
        bh = float(backtest_result.benchmark_curve.iloc[-1]) - 1.0
    else:
        m  = backtest_result
        bh = m.get("benchmark_return", "")

    row = {
        "date":               today,
        "cumulative_return":  round(float(m.get("cumulative_return",  0)), 4),
        "annualised_return":  round(float(m.get("annualised_return",  0)), 4),
        "annualised_vol":     round(float(m.get("annualised_vol",     0)), 4),
        "sharpe_ratio":       round(float(m.get("sharpe_ratio",       0)), 4),
        "max_drawdown":       round(float(m.get("max_drawdown",       0)), 4),
        "win_rate":           round(float(m.get("win_rate",           0)), 4),
        "total_trades":       int(m.get("total_trades", 0)),
        "n_days":             int(m.get("n_days", 0)),
        "benchmark_return":   round(float(bh), 4) if bh != "" else "",
    }

    # Load existing history and append (one row per backtest run)
    if out.exists():
        try:
            history = pd.read_csv(out)
        except Exception:
            history = pd.DataFrame(columns=_BACKTEST_COLS)
    else:
        history = pd.DataFrame(columns=_BACKTEST_COLS)

    updated = pd.concat([history, pd.DataFrame([row])], ignore_index=True)
    updated = updated.drop_duplicates(subset=["date"], keep="last")
    updated = updated.sort_values("date").reset_index(drop=True)

    _write_csv(out, updated, _BACKTEST_COLS)
    logger.info("[dashboard] backtest.csv → %d rows total", len(updated))
    return out


def export_equity_curve(backtest_result) -> Path:
    """Write equity_curve.csv for the JS line chart.

    Creates a two-series CSV (strategy + benchmark) indexed by date.
    Omits write if backtest_result is None.
    """
    _DIR.mkdir(parents=True, exist_ok=True)
    out = _DIR / "equity_curve.csv"

    if backtest_result is None or not hasattr(backtest_result, "equity_curve"):
        _write_empty(out, _EQUITY_COLS)
        return out

    ec = backtest_result.equity_curve.rename("strategy")
    bh = backtest_result.benchmark_curve.rename("benchmark")
    df = pd.concat([ec, bh], axis=1).dropna()
    df.index.name = "date"
    df = df.reset_index()
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")

    _write_csv(out, df, _EQUITY_COLS)
    logger.info("[dashboard] equity_curve.csv → %d rows", len(df))
    return out


def export_all(
    predictions=None,
    metrics: Optional[dict] = None,
    backtest_result=None,
    run_date: Optional[str] = None,
) -> dict[str, Path]:
    """Convenience wrapper: export all four dashboard CSVs in one call.

    Returns a dict mapping file label → Path.
    """
    today = run_date or date.today().isoformat()
    return {
        "predictions":  export_predictions(predictions, today),
        "metrics":      export_metrics(metrics, today),
        "backtest":     export_backtest(backtest_result, today),
        "equity_curve": export_equity_curve(backtest_result),
    }


# ── Internal helpers ──────────────────────────────────────────────────────────


def _write_empty(path: Path, cols: list[str]) -> None:
    pd.DataFrame(columns=cols).to_csv(path, index=False)


def _write_csv(path: Path, df: pd.DataFrame, cols: list[str]) -> None:
    """Write *df* to *path* keeping only known columns in canonical order."""
    present = [c for c in cols if c in df.columns]
    df[present].to_csv(path, index=False)
