"""Historical close-to-close direction statistics."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from shared.validation import normalize_yahoo_ticker
from src.ingestion.fetcher import DataFetcher


PERIODS = (20, 60, 90, 120)


def direction_statistics(ticker: str, period: int, raw_path: str) -> dict:
    ticker = normalize_yahoo_ticker(ticker)
    if period not in PERIODS:
        raise ValueError("Period must be 20, 60, 90 or 120 trading days.")

    today = datetime.now(timezone.utc).date()
    prices = DataFetcher(raw_path).fetch_ticker(
        ticker, (today - timedelta(days=550)).isoformat(), (today + timedelta(days=1)).isoformat()
    )
    if prices.empty or "close" not in prices:
        raise ValueError(f"No price history found for {ticker}.")
    prices = prices.sort_index()
    # Exclude today's potentially incomplete daily bar.
    prices = prices[prices.index.date < today]
    closes = pd.to_numeric(prices["close"].tail(period + 1), errors="coerce")
    if len(closes) < 2:
        raise ValueError(f"Not enough completed price history for {ticker}.")
    if closes.index.has_duplicates or not np.isfinite(closes).all() or (closes <= 0).any():
        raise ValueError(f"Invalid close prices in {ticker} history.")

    returns = closes.pct_change().iloc[1:] * 100
    if not np.isfinite(returns).all():
        raise ValueError(f"Invalid daily returns in {ticker} history.")
    up = returns[returns > 0]
    down = returns[returns < 0]
    count = len(returns)
    return {
        "ticker": ticker,
        "period": period,
        "sessions": count,
        "as_of": closes.index[-1].date().isoformat(),
        "up_rate": len(up) / count * 100,
        "down_rate": len(down) / count * 100,
        "flat_count": count - len(up) - len(down),
        "average_up_move": float(up.mean()) if len(up) else None,
        "average_down_move": float(down.mean()) if len(down) else None,
    }
