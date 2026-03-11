"""
sentiment_engine/data_loader.py
================================
Reads raw headline CSV files from data/news/ and returns a clean,
validated DataFrame ready for feature engineering.

Expected input file format (one or many CSVs in data/news/):
    date,ticker,headline[,source,url,score_override]
    2026-03-11,NVDA,"NVIDIA crushes Q4 earnings estimates",...

Files may be named anything – all *.csv files in the news directory
are loaded and concatenated.
"""

from __future__ import annotations

import glob
from pathlib import Path

import pandas as pd

from sentiment_engine.config import (
    NEWS_RAW_DIR,
    NEWS_REQUIRED_COLS,
    TICKERS,
)
from shared.logger import get_logger
from shared.validation import drop_null_rows, require_columns

log = get_logger(__name__)


# ── Public API ────────────────────────────────────────────────────────────────

def load_news(
    news_dir: Path = NEWS_RAW_DIR,
    tickers: list[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> pd.DataFrame:
    """Load all headline CSVs from *news_dir*, filter, validate and return.

    Parameters
    ----------
    news_dir:   Directory that contains *.csv headline files.
    tickers:    If given, keep only rows for these tickers.
    start_date: ISO date string – keep rows on or after this date.
    end_date:   ISO date string – keep rows on or before this date.

    Returns
    -------
    DataFrame with columns: date (datetime64), ticker (str), headline (str)
    plus any optional columns present in the source files.
    """
    allowed = [t.upper() for t in (tickers or TICKERS)]
    csv_files = sorted(glob.glob(str(news_dir / "*.csv")))

    if not csv_files:
        log.warning("No headline CSV files found in %s", news_dir)
        return _empty_frame()

    frames: list[pd.DataFrame] = []
    for path in csv_files:
        try:
            df = _load_single(path)
            frames.append(df)
        except Exception as exc:
            log.warning("Skipping %s – %s", path, exc)

    if not frames:
        log.warning("All headline files failed to load.")
        return _empty_frame()

    combined = pd.concat(frames, ignore_index=True)

    # ── Normalise ──────────────────────────────────────────────────────────
    combined["ticker"]   = combined["ticker"].str.strip().str.upper()
    combined["headline"] = combined["headline"].str.strip()
    combined["date"]     = pd.to_datetime(combined["date"], errors="coerce")

    # ── Drop nulls ────────────────────────────────────────────────────────
    combined = drop_null_rows(
        combined, subset=["date", "ticker", "headline"], context="data_loader"
    )

    # ── Filter universe ───────────────────────────────────────────────────
    combined = combined[combined["ticker"].isin(allowed)].copy()

    # ── Date range ────────────────────────────────────────────────────────
    if start_date:
        combined = combined[combined["date"] >= pd.Timestamp(start_date)]
    if end_date:
        combined = combined[combined["date"] <= pd.Timestamp(end_date)]

    # ── Deduplicate exact duplicates (same headline on same day) ──────────
    combined = combined.drop_duplicates(subset=["date", "ticker", "headline"])
    combined = combined.sort_values(["date", "ticker"]).reset_index(drop=True)

    log.info(
        "Loaded %d headlines for %d tickers (%s to %s)",
        len(combined),
        combined["ticker"].nunique(),
        combined["date"].min().date() if len(combined) else "–",
        combined["date"].max().date() if len(combined) else "–",
    )
    return combined


# ── Helpers ───────────────────────────────────────────────────────────────────

def _load_single(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str)
    require_columns(df, NEWS_REQUIRED_COLS, context=path)
    return df


def _empty_frame() -> pd.DataFrame:
    return pd.DataFrame(columns=NEWS_REQUIRED_COLS)
