"""
sentiment_engine/sentiment_features.py
=======================================
Compute per-headline sentiment scores using VADER (required) and
FinBERT (optional – uses `HAS_FINBERT` flag for graceful fallback).

Public functions
----------------
score_vader(texts)   -> pd.DataFrame   columns: [vader_compound, vader_pos, vader_neg, vader_neu]
score_finbert(texts) -> pd.DataFrame   columns: [finbert_pos, finbert_neg, finbert_neu]
                                        (all NaN when transformers / torch not available)
score_headlines(df)  -> pd.DataFrame   enriches input df with all score columns
"""

from __future__ import annotations

import warnings
from typing import Sequence

import numpy as np
import pandas as pd

from sentiment_engine.config import (
    FINBERT_BATCH_SIZE,
    FINBERT_MAX_LENGTH,
    FINBERT_MODEL_NAME,
)
from sentiment_engine.text_cleaning import clean_series

# ── VADER ─────────────────────────────────────────────────────────────────────
try:
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

    _vader = SentimentIntensityAnalyzer()
    HAS_VADER = True
except ImportError:  # pragma: no cover
    HAS_VADER = False
    _vader = None  # type: ignore[assignment]

# ── FinBERT (optional) ────────────────────────────────────────────────────────
HAS_FINBERT = False
_finbert_pipeline = None  # lazy-loaded on first call

def _load_finbert():
    """Load FinBERT pipeline once; caches in module-level variable."""
    global HAS_FINBERT, _finbert_pipeline
    if _finbert_pipeline is not None:
        return _finbert_pipeline
    try:
        from transformers import pipeline  # type: ignore[import]

        _finbert_pipeline = pipeline(
            "text-classification",
            model=FINBERT_MODEL_NAME,
            tokenizer=FINBERT_MODEL_NAME,
            top_k=None,                   # return all label scores
            truncation=True,
            max_length=FINBERT_MAX_LENGTH,
            device=-1,                    # CPU; change to 0 for GPU
        )
        HAS_FINBERT = True
    except Exception as exc:           # ImportError, OSError (no model), etc.
        warnings.warn(
            f"FinBERT unavailable – falling back to NaN scores. Reason: {exc}",
            RuntimeWarning,
            stacklevel=2,
        )
        HAS_FINBERT = False
        _finbert_pipeline = None
    return _finbert_pipeline


# ── VADER scoring ─────────────────────────────────────────────────────────────

def score_vader(texts: Sequence[str]) -> pd.DataFrame:
    """Return VADER scores for a list of (cleaned) headline strings.

    Columns: vader_compound, vader_pos, vader_neg, vader_neu
    If vaderSentiment is not installed, all columns are NaN.
    """
    if not HAS_VADER:
        return pd.DataFrame(
            {
                "vader_compound": np.nan,
                "vader_pos":      np.nan,
                "vader_neg":      np.nan,
                "vader_neu":      np.nan,
            },
            index=range(len(texts)),
        )

    rows = []
    for t in texts:
        scores = _vader.polarity_scores(t if t else "")
        rows.append(
            {
                "vader_compound": scores["compound"],
                "vader_pos":      scores["pos"],
                "vader_neg":      scores["neg"],
                "vader_neu":      scores["neu"],
            }
        )
    return pd.DataFrame(rows)


# ── FinBERT scoring ───────────────────────────────────────────────────────────

_LABEL_MAP = {"positive": "finbert_pos", "negative": "finbert_neg", "neutral": "finbert_neu"}


def score_finbert(texts: Sequence[str]) -> pd.DataFrame:
    """Return FinBERT scores for a list of headline strings.

    Columns: finbert_pos, finbert_neg, finbert_neu
    All NaN if transformers or the model are unavailable.
    """
    nan_df = pd.DataFrame(
        {"finbert_pos": np.nan, "finbert_neg": np.nan, "finbert_neu": np.nan},
        index=range(len(texts)),
    )

    pipe = _load_finbert()
    if not HAS_FINBERT or pipe is None:
        return nan_df

    try:
        texts_list = [t if t else " " for t in texts]
        # Process in batches to avoid OOM on large inputs
        all_rows: list[dict] = []
        for i in range(0, len(texts_list), FINBERT_BATCH_SIZE):
            batch = texts_list[i : i + FINBERT_BATCH_SIZE]
            results = pipe(batch)
            for item in results:
                row: dict[str, float] = {
                    "finbert_pos": np.nan,
                    "finbert_neg": np.nan,
                    "finbert_neu": np.nan,
                }
                for label_score in item:
                    col = _LABEL_MAP.get(label_score["label"].lower())
                    if col:
                        row[col] = label_score["score"]
                all_rows.append(row)
        return pd.DataFrame(all_rows)
    except Exception as exc:
        warnings.warn(f"FinBERT scoring failed: {exc}", RuntimeWarning, stacklevel=2)
        return nan_df


# ── Combined ──────────────────────────────────────────────────────────────────

def score_headlines(df: pd.DataFrame) -> pd.DataFrame:
    """Enrich *df* (which must have a 'headline' column) with all score columns.

    The 'headline' column is cleaned in-place (stored as 'headline_clean').
    Original 'headline' text is preserved.

    Returns a new DataFrame with added columns:
        headline_clean, vader_compound, vader_pos, vader_neg, vader_neu,
        finbert_pos, finbert_neg, finbert_neu
    """
    df = df.copy()
    df["headline_clean"] = clean_series(df["headline"])
    texts = df["headline_clean"].tolist()

    vader_df   = score_vader(texts)
    finbert_df = score_finbert(texts)

    vader_df.index   = df.index
    finbert_df.index = df.index

    return pd.concat([df, vader_df, finbert_df], axis=1)
