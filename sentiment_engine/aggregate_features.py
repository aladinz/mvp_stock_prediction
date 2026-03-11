"""
sentiment_engine/aggregate_features.py
=======================================
Roll per-headline scores up to daily ticker-level features.

Pipeline
--------
scored_df  (one row per headline)
    └─► aggregate_daily()    → one row per (ticker, date) with daily stats
            └─► add_rolling_features()  → adds 3-day / 5-day rolling windows

Output feature columns (matches config.FEATURE_COLS):
    vader_mean, vader_std, vader_pos_ratio, vader_neg_ratio, headline_count,
    vader_mean_3d, vader_mean_5d, vader_momentum_3d,
    finbert_pos_mean, finbert_neg_mean, finbert_neu_mean
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from sentiment_engine.config import SENTIMENT_WINDOWS


# ── Daily aggregation ─────────────────────────────────────────────────────────

def aggregate_daily(scored_df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate per-headline scores to daily ticker level.

    Parameters
    ----------
    scored_df : pd.DataFrame
        Output of sentiment_features.score_headlines().
        Required columns: date, ticker, vader_compound, vader_pos, vader_neg,
                          finbert_pos, finbert_neg, finbert_neu.

    Returns
    -------
    pd.DataFrame
        One row per (ticker, date).  Missing FinBERT columns are handled
        gracefully (they remain NaN in the output).
    """
    df = scored_df.copy()
    df["date"] = pd.to_datetime(df["date"])

    agg_spec: dict[str, object] = {
        "vader_compound":  "mean",
        "vader_pos":       "mean",
        "vader_neg":       "mean",
        "headline":        "count",          # headline_count
    }

    # Include FinBERT columns only if present and non-all-NaN
    for col in ("finbert_pos", "finbert_neg", "finbert_neu"):
        if col in df.columns and df[col].notna().any():
            agg_spec[col] = "mean"

    grouped = df.groupby(["ticker", "date"]).agg(agg_spec).reset_index()

    # Rename to stable feature names
    rename_map = {
        "vader_compound": "vader_mean",
        "vader_pos":      "vader_pos_ratio",
        "vader_neg":      "vader_neg_ratio",
        "headline":       "headline_count",
    }
    for col in ("finbert_pos", "finbert_neg", "finbert_neu"):
        if col in grouped.columns:
            rename_map[col] = f"{col}_mean"

    grouped.rename(columns=rename_map, inplace=True)

    # vader_std requires a separate groupby (std on compound)
    std_df = (
        df.groupby(["ticker", "date"])["vader_compound"]
        .std()
        .fillna(0.0)
        .rename("vader_std")
        .reset_index()
    )
    grouped = grouped.merge(std_df, on=["ticker", "date"], how="left")

    # Ensure finbert columns exist (filled with NaN) even when absent
    for col_name in ("finbert_pos_mean", "finbert_neg_mean", "finbert_neu_mean"):
        if col_name not in grouped.columns:
            grouped[col_name] = np.nan

    grouped.sort_values(["ticker", "date"], inplace=True)
    grouped.reset_index(drop=True, inplace=True)
    return grouped


# ── Rolling features ──────────────────────────────────────────────────────────

def add_rolling_features(agg_df: pd.DataFrame) -> pd.DataFrame:
    """Add rolling-window vader features per ticker.

    Adds columns (using windows from config.SENTIMENT_WINDOWS):
        vader_mean_3d    — 3-day rolling mean of daily vader_mean
        vader_mean_5d    — 5-day rolling mean
        vader_momentum_3d — vader_mean minus its 3-day rolling mean
                            (how much today's sentiment diverges from recent trend)

    Parameters
    ----------
    agg_df : pd.DataFrame
        Output of aggregate_daily().

    Returns
    -------
    pd.DataFrame
        Same shape with additional rolling columns.
    """
    df = agg_df.copy()
    df.sort_values(["ticker", "date"], inplace=True)

    short_win = SENTIMENT_WINDOWS[0]   # 3
    long_win  = SENTIMENT_WINDOWS[1]   # 5

    # Compute rolling windows per ticker without groupby.apply (avoids
    # pandas 2.x behaviour where the key column can be dropped from the result).
    col_short = f"vader_mean_{short_win}d"
    col_long  = f"vader_mean_{long_win}d"
    col_mom   = f"vader_momentum_{short_win}d"

    df[col_short] = np.nan
    df[col_long]  = np.nan
    df[col_mom]   = np.nan

    for ticker_val in df["ticker"].unique():
        mask = df["ticker"] == ticker_val
        vm   = df.loc[mask, "vader_mean"]
        roll_short = vm.rolling(window=short_win, min_periods=1).mean()
        roll_long  = vm.rolling(window=long_win,  min_periods=1).mean()
        df.loc[mask, col_short] = roll_short.values
        df.loc[mask, col_long]  = roll_long.values
        df.loc[mask, col_mom]   = (vm - roll_short).values

    df.reset_index(drop=True, inplace=True)
    return df
