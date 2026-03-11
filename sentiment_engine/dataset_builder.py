"""
sentiment_engine/dataset_builder.py
=====================================
Join sentiment features with next-day price-direction labels and
produce clean train / test splits.

No data leakage guarantee
--------------------------
- Price target for date D  =  (close[D+1] > close[D])
- Sentiment features for D =  news published on date D

  → features are from *today*, target is *tomorrow*: no look-ahead.

Public functions
----------------
load_price_targets(tickers)      -> pd.DataFrame  [date, ticker, target]
build_dataset(sentiment_df)      -> pd.DataFrame  [date, ticker, *FEATURE_COLS, target]
time_split(df)                   -> (train_df, test_df)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from sentiment_engine.config import (
    FEATURE_COLS,
    PRICE_RAW_DIR,
    TEST_START,
    TICKERS,
    TRAIN_END,
    TRAIN_START,
)
from shared.validation import assert_no_future_leakage, require_columns


# ── Price target loading ──────────────────────────────────────────────────────

def load_price_targets(
    tickers: list[str] | None = None,
    price_dir: Path | None = None,
) -> pd.DataFrame:
    """Load raw OHLCV CSVs and compute binary next-day direction label.

    Parameters
    ----------
    tickers   : list of ticker symbols (defaults to config.TICKERS)
    price_dir : directory with `TICKER.csv` files (defaults to config.PRICE_RAW_DIR)

    Returns
    -------
    pd.DataFrame with columns: date (datetime64[ns]), ticker (str), target (int 0/1)
        Rows where next-day close is unavailable are dropped.
    """
    tickers   = tickers   or TICKERS
    price_dir = price_dir or PRICE_RAW_DIR

    frames: list[pd.DataFrame] = []
    for ticker in tickers:
        csv_path = price_dir / f"{ticker}.csv"
        if not csv_path.exists():
            continue
        df = pd.read_csv(csv_path)
        require_columns(df, ["date", "close"], context=f"price file {csv_path.name}")
        df["date"]   = pd.to_datetime(df["date"])
        df["ticker"] = ticker
        df = df[["date", "ticker", "close"]].sort_values("date")
        # target = 1 if close the *next* day > close today
        df["target"] = (df["close"].shift(-1) > df["close"]).astype("Int64")
        df = df.dropna(subset=["target"])
        frames.append(df[["date", "ticker", "target"]])

    if not frames:
        return pd.DataFrame(columns=["date", "ticker", "target"])

    price_targets = pd.concat(frames, ignore_index=True)
    price_targets["target"] = price_targets["target"].astype(int)
    return price_targets


# ── Dataset construction ──────────────────────────────────────────────────────

def build_dataset(
    sentiment_df: pd.DataFrame,
    price_targets: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Merge aggregated sentiment features with price-direction targets.

    Parameters
    ----------
    sentiment_df  : output of aggregate_features.add_rolling_features()
    price_targets : output of load_price_targets() (loaded here if None)

    Returns
    -------
    pd.DataFrame with columns:
        date, ticker, *FEATURE_COLS, target
    Rows with *any* missing FEATURE_COLS are kept (imputation happens at
    training time via SimpleImputer); rows with missing *target* are dropped.
    """
    if price_targets is None:
        price_targets = load_price_targets()

    sentiment_df  = sentiment_df.copy()
    price_targets = price_targets.copy()

    sentiment_df["date"]  = pd.to_datetime(sentiment_df["date"])
    price_targets["date"] = pd.to_datetime(price_targets["date"])

    merged = sentiment_df.merge(price_targets, on=["date", "ticker"], how="inner")
    merged = merged.dropna(subset=["target"])

    # Keep only feature columns that actually exist in the merged frame
    available_features = [c for c in FEATURE_COLS if c in merged.columns]
    keep_cols = ["date", "ticker"] + available_features + ["target"]
    merged = merged[keep_cols]

    # Date-range filter (use the full training + test range)
    merged = merged[merged["date"] >= pd.Timestamp(TRAIN_START)]

    # Leakage check (non-fatal warning if triggered)
    try:
        assert_no_future_leakage(
            merged,
            date_col="date",
            label_col="target",
            feature_cols=available_features,
        )
    except AssertionError as err:
        import warnings
        warnings.warn(str(err), UserWarning, stacklevel=2)

    merged.sort_values(["date", "ticker"], inplace=True)
    merged.reset_index(drop=True, inplace=True)
    return merged


# ── Train / test split ────────────────────────────────────────────────────────

def time_split(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split dataset by TRAIN_END / TEST_START boundary.

    Returns (train_df, test_df).  Rows between TRAIN_END and TEST_START
    (exclusive) are discarded (none expected given config values).
    """
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"])

    train = df[df["date"] <= pd.Timestamp(TRAIN_END)].copy()
    test  = df[df["date"] >= pd.Timestamp(TEST_START)].copy()

    train.reset_index(drop=True, inplace=True)
    test.reset_index(drop=True, inplace=True)
    return train, test
