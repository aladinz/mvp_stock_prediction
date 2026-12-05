"""
shared/validation.py
====================
Lightweight DataFrame / value guards reused across both engines.

None of these functions contain ML or business logic – they are pure
defensive-programming utilities.
"""

from __future__ import annotations

import re

import pandas as pd


# ── DataFrame guards ──────────────────────────────────────────────────────────

def require_columns(df: pd.DataFrame, required: list[str], context: str = "") -> None:
    """Raise ValueError if any *required* columns are missing from *df*."""
    missing = [c for c in required if c not in df.columns]
    if missing:
        where = f" [{context}]" if context else ""
        raise ValueError(f"Missing required columns{where}: {missing}")


def drop_null_rows(
    df: pd.DataFrame,
    subset: list[str] | None = None,
    context: str = "",
) -> pd.DataFrame:
    """Drop rows with nulls in *subset* columns and log the count removed."""
    before = len(df)
    df = df.dropna(subset=subset)
    removed = before - len(df)
    if removed:
        import warnings
        warnings.warn(
            f"[{context}] Dropped {removed} rows with null values "
            f"(subset={subset}). {len(df)} rows remain.",
            stacklevel=2,
        )
    return df


def assert_no_future_leakage(
    df: pd.DataFrame,
    date_col: str,
    label_col: str,
    feature_cols: list[str],
) -> None:
    """Raise AssertionError if any feature column name contains the label column name.

    This is a naming-level heuristic – not a full causal-graph audit – but it
    catches the most common accidental leakage patterns.
    """
    leaky = [c for c in feature_cols if label_col in c]
    if leaky:
        raise AssertionError(
            f"Possible future leakage: feature columns contain label name '{label_col}': {leaky}"
        )


# ── Value guards ──────────────────────────────────────────────────────────────

def normalize_yahoo_ticker(ticker: str) -> str:
    """Normalize and validate a Yahoo Finance symbol."""
    ticker = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=-]{0,19}", ticker):
        raise ValueError("Enter a valid Yahoo Finance ticker symbol.")
    return ticker


def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    """Return *value* clamped to [lo, hi]."""
    return max(lo, min(hi, value))


def is_valid_date_string(s: str) -> bool:
    """Return True if *s* is a valid ISO-format date (YYYY-MM-DD)."""
    import re
    return bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(s).strip()))
