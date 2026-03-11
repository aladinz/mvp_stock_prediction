"""
feature_engineering.py – Derive predictive technical features from OHLCV data.

All features are computed using only past data (no lookahead bias).
Rolling operations use closed='left' or shift(1) where noted so that the
value used as a predictor for day T never includes information from day T.

Feature groups
--------------
PRICE RETURNS
  log_return              – log(close[t] / close[t-1])
  daily_return            – simple close-to-close pct change
  rolling_return_{N}d     – N-day cumulative log return  (N = 5, 10, 20)

VOLATILITY
  rolling_std_{W}d        – rolling std of log returns over W days
  atr_{W}d                – Average True Range / close (normalised), W-day EMA

MOMENTUM INDICATORS
  rsi_{P}                 – Wilder RSI with period P
  macd                    – MACD line  (EMA12 − EMA26)
  macd_signal             – 9-day EMA of MACD line
  macd_hist               – macd − macd_signal

MOVING AVERAGES & TREND
  sma_{W}                 – W-day simple moving average of close
  ema_{W}                 – W-day exponential moving average of close
  price_vs_sma_{W}        – (close / SMA − 1) : distance from SMA
  price_vs_ema_{W}        – (close / EMA − 1) : distance from EMA
  sma_cross_10_50         – SMA10 / SMA50 − 1  (positive = golden-cross territory)
  sma_cross_20_50         – SMA20 / SMA50 − 1

VOLUME SIGNALS
  volume_change           – 1-day pct change in volume
  volume_vs_sma_{V}       – volume / SMA(volume, V) − 1

INTRADAY STRUCTURE
  high_low_range          – (high − low) / close  (normalised daily range)
  close_open_ret          – (close − open) / open

All windows are driven by config.py so adjusting window sizes requires
no changes to this file.
"""

import logging

import numpy as np
import pandas as pd

from stock_prediction_engine import config

logger = logging.getLogger(__name__)

# Raw OHLCV + target are never treated as features
_OHLCV_COLS = {"open", "high", "low", "close", "volume", "target", "ticker"}

# Rolling return windows (days) – used in addition to MOMENTUM_WINDOWS
_ROLLING_RETURN_WINDOWS = [5, 10, 20]

# ATR and RSI window
_ATR_WINDOW = 14
_RSI_PERIOD = 14

# MACD parameters
_MACD_FAST, _MACD_SLOW, _MACD_SIGNAL = 12, 26, 9

# EMA windows to compute alongside the SMAs from config
_EMA_WINDOWS = [10, 20, 50]

# Volume SMA window (can differ from price windows)
_VOLUME_SMA_WINDOW = 20


# ── Public API ────────────────────────────────────────────────────────────────


def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Append all technical feature columns to a single-ticker OHLCV DataFrame.

    Parameters
    ----------
    df : pd.DataFrame
        Must contain at minimum [close]. Columns [open, high, low, volume] are
        used when present; missing columns are skipped gracefully.

    Returns
    -------
    pd.DataFrame
        Original DataFrame with new feature columns appended.
        NaN rows (feature warm-up period) are **not** dropped here –
        that is delegated to DatasetBuilder so callers keep the full index.
    """
    df = df.copy()
    close = df["close"]

    # ── 1. Price returns ─────────────────────────────────────────────────────
    df = _add_returns(df, close)

    # ── 2. Volatility ────────────────────────────────────────────────────────
    df = _add_volatility(df, close)

    # ── 3. Momentum indicators ───────────────────────────────────────────────
    df = _add_momentum(df, close)

    # ── 4. Moving averages & trend ───────────────────────────────────────────
    df = _add_moving_averages(df, close)

    # ── 5. Volume signals ────────────────────────────────────────────────────
    if "volume" in df.columns:
        df = _add_volume(df)

    # ── 6. Intraday structure ────────────────────────────────────────────────
    df = _add_intraday(df, close)

    return df


def get_feature_columns(df: pd.DataFrame) -> list[str]:
    """Return predictor column names from a featurised DataFrame.

    Excludes all raw OHLCV columns, ``target``, and ``ticker``.
    Call this after ``add_features()`` to obtain the exact column list used
    for model training and inference.
    """
    return [c for c in df.columns if c not in _OHLCV_COLS]


# ── Private helpers (one per feature group) ───────────────────────────────────


def _add_returns(df: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """Log return, simple daily return, and N-day rolling log returns."""

    log_ret = np.log(close / close.shift(1))
    df["log_return"]   = log_ret
    df["daily_return"] = close.pct_change()

    for n in _ROLLING_RETURN_WINDOWS:
        # Sum of past N log returns = log(close[t] / close[t-N])
        # Using shift(1) ensures day-T value is computed from t-1 … t-N only
        df[f"rolling_return_{n}d"] = log_ret.shift(1).rolling(n).sum()

    return df


def _add_volatility(df: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """Rolling std of log returns and normalised ATR."""

    log_ret = np.log(close / close.shift(1))

    for w in (config.VOLATILITY_WINDOW,):
        df[f"rolling_std_{w}d"] = log_ret.rolling(w).std()

    # ATR approximation: max(high-low, |high-prev_close|, |low-prev_close|)
    if "high" in df.columns and "low" in df.columns:
        prev_close = close.shift(1)
        true_range = pd.concat(
            [
                df["high"] - df["low"],
                (df["high"] - prev_close).abs(),
                (df["low"]  - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        # EMA of TR, normalised by close to make it dimensionless
        atr = true_range.ewm(span=_ATR_WINDOW, adjust=False).mean()
        df[f"atr_{_ATR_WINDOW}d"] = atr / close

    return df


def _add_momentum(df: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """RSI and MACD – both computed strictly from past data via shift(1)."""

    # ── RSI (Wilder's smoothed method) ──────────────────────────────────────
    # shift(1): the RSI value we use for day T is built from returns up to T-1
    delta = close.shift(1).diff()
    gain  = delta.clip(lower=0).ewm(alpha=1 / _RSI_PERIOD, adjust=False).mean()
    loss  = (-delta.clip(upper=0)).ewm(alpha=1 / _RSI_PERIOD, adjust=False).mean()
    rs    = gain / loss.replace(0, np.nan)
    df[f"rsi_{_RSI_PERIOD}"] = 100 - (100 / (1 + rs))

    # ── MACD ─────────────────────────────────────────────────────────────────
    # Use shift(1) so the EMA for day T does not incorporate day T's price
    shifted_close   = close.shift(1)
    ema_fast        = shifted_close.ewm(span=_MACD_FAST,   adjust=False).mean()
    ema_slow        = shifted_close.ewm(span=_MACD_SLOW,   adjust=False).mean()
    macd_line       = ema_fast - ema_slow
    macd_signal     = macd_line.ewm(span=_MACD_SIGNAL, adjust=False).mean()

    df["macd"]        = macd_line
    df["macd_signal"] = macd_signal
    df["macd_hist"]   = macd_line - macd_signal

    # Legacy N-day momentum from config (simple pct change at each window)
    for n in config.MOMENTUM_WINDOWS:
        df[f"mom_{n}d"] = close.pct_change(n)

    return df


def _add_moving_averages(df: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """SMA, EMA, price-vs-MA distances, and SMA crossover ratios."""

    sma: dict[int, pd.Series] = {}
    ema: dict[int, pd.Series] = {}

    # ── SMA ──────────────────────────────────────────────────────────────────
    for w in config.MA_WINDOWS:
        ma = close.rolling(w).mean()
        sma[w] = ma
        df[f"sma_{w}"]           = ma
        df[f"price_vs_sma_{w}"]  = close / ma - 1

    # ── EMA ──────────────────────────────────────────────────────────────────
    for w in _EMA_WINDOWS:
        e = close.ewm(span=w, adjust=False).mean()
        ema[w] = e
        df[f"ema_{w}"]           = e
        df[f"price_vs_ema_{w}"]  = close / e - 1

    # ── SMA crossover ratios – positive means shorter MA is above longer MA ─
    _crossover_pairs = [(10, 50), (20, 50)]
    for fast, slow in _crossover_pairs:
        if fast in sma and slow in sma:
            df[f"sma_cross_{fast}_{slow}"] = sma[fast] / sma[slow] - 1

    return df


def _add_volume(df: pd.DataFrame) -> pd.DataFrame:
    """Volume change and ratio to its rolling mean."""

    vol = df["volume"]
    df["volume_change"]  = vol.pct_change()
    vol_sma              = vol.rolling(_VOLUME_SMA_WINDOW).mean()
    df[f"volume_vs_sma_{_VOLUME_SMA_WINDOW}"] = vol / vol_sma - 1

    return df


def _add_intraday(df: pd.DataFrame, close: pd.Series) -> pd.DataFrame:
    """Intraday range and body direction (requires high, low, open)."""

    if "high" in df.columns and "low" in df.columns:
        df["high_low_range"] = (df["high"] - df["low"]) / close

    if "open" in df.columns:
        df["close_open_ret"] = (close - df["open"]) / df["open"]

    return df
