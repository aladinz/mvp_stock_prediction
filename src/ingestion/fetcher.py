"""
Data ingestion module.

Fetches daily OHLCV data from Yahoo Finance for a configurable universe
of US equities and caches the results to CSV for offline / incremental use.
"""

import logging
from pathlib import Path

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)


class DataFetcher:
    """Download and cache OHLCV price data from Yahoo Finance."""

    def __init__(self, raw_path: str) -> None:
        self.raw_path = Path(raw_path)
        self.raw_path.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def fetch_ticker(self, ticker: str, start: str, end: str) -> pd.DataFrame:
        """Download OHLCV data for a single ticker.

        Returns an empty DataFrame on failure so callers can skip gracefully.
        """
        try:
            raw = yf.download(
                ticker,
                start=start,
                end=end,
                progress=False,
                auto_adjust=True,
            )
        except Exception as exc:
            logger.error("Download failed for %s: %s", ticker, exc)
            return pd.DataFrame()

        if raw.empty:
            logger.warning("No data returned for %s", ticker)
            return pd.DataFrame()

        # yfinance >=0.2 may return a MultiIndex; flatten to single level
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)

        raw.columns = [c.lower() for c in raw.columns]
        raw.index.name = "date"
        return raw

    def fetch_universe(
        self, tickers: list[str], start: str, end: str
    ) -> dict[str, pd.DataFrame]:
        """Download OHLCV data for every ticker in *tickers* and cache to disk."""
        data: dict[str, pd.DataFrame] = {}
        for ticker in tickers:
            logger.info("Fetching %s (%s → %s)", ticker, start, end)
            df = self.fetch_ticker(ticker, start, end)
            if not df.empty:
                data[ticker] = df
                self._save_raw(ticker, df)
        return data

    def load_universe(self, tickers: list[str]) -> dict[str, pd.DataFrame]:
        """Load all previously cached tickers from disk."""
        result: dict[str, pd.DataFrame] = {}
        for ticker in tickers:
            df = self.load_raw(ticker)
            if not df.empty:
                result[ticker] = df
        return result

    def load_raw(self, ticker: str) -> pd.DataFrame:
        """Load a single cached ticker CSV, returning an empty DataFrame if missing."""
        path = self.raw_path / f"{ticker}.csv"
        if path.exists():
            return pd.read_csv(path, index_col="date", parse_dates=True)
        return pd.DataFrame()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _save_raw(self, ticker: str, df: pd.DataFrame) -> None:
        path = self.raw_path / f"{ticker}.csv"
        df.to_csv(path)
        logger.debug("Saved raw data for %s → %s", ticker, path)
