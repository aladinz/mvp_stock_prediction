"""
Feature engineering module.

Derives a set of interpretable technical indicators from raw OHLCV data
and constructs the binary classification target (next-day return direction).

Feature groups
--------------
  Past returns       – momentum signals at multiple horizons
  MA ratios          – trend / mean-reversion signals
  RSI                – overbought / oversold indicator
  Volatility         – realised vol at two windows
  Volume             – relative activity vs. recent baseline
  Intraday           – high-low range and close-open return
  Calendar           – day-of-week seasonality
"""

import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)


class FeatureEngineer:
    """Build a labelled feature matrix from raw OHLCV price data."""

    def __init__(self, config: dict) -> None:
        self.return_windows: list[int] = config.get("return_windows", [1, 5, 10, 20])
        self.ma_windows: list[int] = config.get("ma_windows", [10, 20, 50])
        self.rsi_period: int = config.get("rsi_period", 14)
        self.volume_ma_window: int = config.get("volume_ma_window", 20)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build_features(self, df: pd.DataFrame) -> pd.DataFrame:
        """Return a feature matrix (including *target*) for a single ticker.

        Rows with NaN are dropped so the callers always receive a clean matrix.
        """
        f = pd.DataFrame(index=df.index)

        # ── Target ──────────────────────────────────────────────────────
        # 1 if next-day close is higher than today's close, else 0
        f["target"] = (df["close"].shift(-1) > df["close"]).astype(int)

        # ── Past returns ────────────────────────────────────────────────
        for w in self.return_windows:
            f[f"return_{w}d"] = df["close"].pct_change(w)

        # ── Moving-average ratios (price position relative to trend) ────
        for w in self.ma_windows:
            ma = df["close"].rolling(w).mean()
            f[f"price_ma{w}_ratio"] = df["close"] / ma - 1

        # ── RSI ─────────────────────────────────────────────────────────
        f["rsi"] = self._rsi(df["close"], self.rsi_period)

        # ── Realised volatility ─────────────────────────────────────────
        daily_ret = df["close"].pct_change()
        f["volatility_10d"] = daily_ret.rolling(10).std()
        f["volatility_20d"] = daily_ret.rolling(20).std()

        # ── Volume features ─────────────────────────────────────────────
        f["volume_change"] = df["volume"].pct_change()
        vol_ma = df["volume"].rolling(self.volume_ma_window).mean()
        f["volume_ma_ratio"] = df["volume"] / vol_ma

        # ── Intraday structure ──────────────────────────────────────────
        f["high_low_range"] = (df["high"] - df["low"]) / df["close"]
        f["close_open_return"] = (df["close"] - df["open"]) / df["open"]

        # ── Calendar ────────────────────────────────────────────────────
        f["day_of_week"] = pd.to_datetime(df.index).dayofweek

        f.dropna(inplace=True)
        return f

    def build_universe_features(
        self, ticker_data: dict[str, pd.DataFrame]
    ) -> dict[str, pd.DataFrame]:
        """Build features for every ticker in *ticker_data*."""
        features: dict[str, pd.DataFrame] = {}
        for ticker, df in ticker_data.items():
            try:
                features[ticker] = self.build_features(df)
            except Exception as exc:
                logger.error("Feature engineering failed for %s: %s", ticker, exc)
        return features

    def get_feature_columns(self) -> list[str]:
        """Return the ordered list of predictor column names (excludes *target*)."""
        cols: list[str] = []
        cols += [f"return_{w}d" for w in self.return_windows]
        cols += [f"price_ma{w}_ratio" for w in self.ma_windows]
        cols += [
            "rsi",
            "volatility_10d",
            "volatility_20d",
            "volume_change",
            "volume_ma_ratio",
            "high_low_range",
            "close_open_return",
            "day_of_week",
        ]
        return cols

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _rsi(prices: pd.Series, period: int = 14) -> pd.Series:
        """Compute the Wilder RSI for a price series."""
        delta = prices.diff()
        gain = delta.clip(lower=0).rolling(period).mean()
        loss = (-delta.clip(upper=0)).rolling(period).mean()
        rs = gain / loss.replace(0, np.nan)
        return 100 - (100 / (1 + rs))
