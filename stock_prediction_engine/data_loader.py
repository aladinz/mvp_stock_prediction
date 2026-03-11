"""
data_loader.py – Download historical OHLCV data from Yahoo Finance.

Public API
----------
DataLoader.fetch(tickers, start, end) → dict[str, pd.DataFrame]
    Returns one clean DataFrame per ticker, indexed by date.
    Tickers that fail to download are skipped with a warning.
"""

import logging
from typing import Optional

import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

# Columns we keep from the raw download (adjusted prices)
_OHLCV_COLS = ["open", "high", "low", "close", "volume"]


class DataLoader:
    """Download and lightly validate OHLCV data from Yahoo Finance."""

    def __init__(self, cache_dir: Optional[str] = None) -> None:
        """
        Parameters
        ----------
        cache_dir : str | None
            If provided, persist raw CSVs here for faster re-runs.
        """
        self._cache_dir = cache_dir
        if cache_dir:
            import os
            os.makedirs(cache_dir, exist_ok=True)

    # ── Public ────────────────────────────────────────────────────────────────

    def fetch(
        self,
        tickers: list[str],
        start: str,
        end: str,
    ) -> dict[str, pd.DataFrame]:
        """Download OHLCV for every ticker and return a per-ticker dict.

        Parameters
        ----------
        tickers : list[str]  – e.g. ["AAPL", "MSFT"]
        start   : str        – ISO date "YYYY-MM-DD"
        end     : str        – ISO date "YYYY-MM-DD"

        Returns
        -------
        dict[str, pd.DataFrame]
            Keys are ticker symbols. Values are DataFrames with columns
            [open, high, low, close, volume] indexed by date.
        """
        result: dict[str, pd.DataFrame] = {}
        for ticker in tickers:
            df = self._load_ticker(ticker, start, end)
            if df is not None and not df.empty:
                result[ticker] = df
        logger.info("Loaded %d / %d tickers", len(result), len(tickers))
        return result

    def fetch_single(self, ticker: str, start: str, end: str) -> pd.DataFrame:
        """Convenience wrapper: fetch one ticker and raise on failure."""
        df = self._load_ticker(ticker, start, end)
        if df is None or df.empty:
            raise ValueError(f"No data returned for {ticker} ({start} → {end})")
        return df

    # ── Internal ──────────────────────────────────────────────────────────────

    def _load_ticker(
        self, ticker: str, start: str, end: str
    ) -> Optional[pd.DataFrame]:
        """Try cache first, then download; return None on any failure."""
        if self._cache_dir:
            cached = self._read_cache(ticker)
            if cached is not None:
                # Slice to requested window
                return cached.loc[start:end]

        return self._download(ticker, start, end)

    def _download(
        self, ticker: str, start: str, end: str
    ) -> Optional[pd.DataFrame]:
        try:
            raw: pd.DataFrame = yf.download(
                ticker,
                start=start,
                end=end,
                progress=False,
                auto_adjust=True,
            )
        except Exception as exc:
            logger.warning("Download failed for %s: %s", ticker, exc)
            return None

        if raw.empty:
            logger.warning("No data for %s in range %s – %s", ticker, start, end)
            return None

        df = self._clean(raw)

        if self._cache_dir:
            self._write_cache(ticker, df)

        return df

    @staticmethod
    def _clean(raw: pd.DataFrame) -> pd.DataFrame:
        """Normalise column names, drop irrelevant columns, sort index."""
        # yfinance ≥0.2 may return MultiIndex columns – flatten
        if isinstance(raw.columns, pd.MultiIndex):
            raw.columns = raw.columns.get_level_values(0)

        raw.columns = [c.lower() for c in raw.columns]
        raw.index.name = "date"
        raw.sort_index(inplace=True)

        # Keep only standard OHLCV columns that are present
        keep = [c for c in _OHLCV_COLS if c in raw.columns]
        df = raw[keep].copy()

        # Drop rows where close price is missing
        df.dropna(subset=["close"], inplace=True)
        return df

    def _cache_path(self, ticker: str) -> str:
        import os
        return os.path.join(self._cache_dir, f"{ticker}.csv")  # type: ignore[arg-type]

    def _read_cache(self, ticker: str) -> Optional[pd.DataFrame]:
        import os
        path = self._cache_path(ticker)
        if os.path.exists(path):
            return pd.read_csv(path, index_col="date", parse_dates=True)
        return None

    def _write_cache(self, ticker: str, df: pd.DataFrame) -> None:
        df.to_csv(self._cache_path(ticker))
