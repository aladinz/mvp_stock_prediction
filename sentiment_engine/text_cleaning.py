"""
sentiment_engine/text_cleaning.py
==================================
Normalise headline text before scoring.

Cleaning steps (in order):
  1. Lower-case
  2. Decode HTML entities (&amp; → &)
  3. Remove URLs
  4. Remove non-ASCII characters (keeps Latin accented chars)
  5. Strip punctuation (keep hyphens inside words: "state-of-the-art")
  6. Collapse multiple whitespace
  7. Truncate to MAX_HEADLINE_CHARS

No NLP library is required – this module is pure Python + re.
"""

from __future__ import annotations

import html
import re

import pandas as pd

from sentiment_engine.config import MAX_HEADLINE_CHARS, STOP_WORDS_EXTRA

# Pre-compiled patterns (module-level for performance)
_URL_RE         = re.compile(r"https?://\S+|www\.\S+")
_NON_ASCII_RE   = re.compile(r"[^\x00-\x7F]+")
_PUNCT_RE       = re.compile(r"(?<!\w)-|-(?!\w)|[^\w\s-]")
_WHITESPACE_RE  = re.compile(r"\s+")

# Build stop-word set lazily
_EXTRA_STOPS: frozenset[str] = frozenset(w.lower() for w in STOP_WORDS_EXTRA)


# ── Public API ────────────────────────────────────────────────────────────────

def clean_headline(text: str) -> str:
    """Return a normalised version of a single headline string."""
    if not isinstance(text, str) or not text.strip():
        return ""

    text = html.unescape(text)                         # &amp; → &
    text = text.lower()
    text = _URL_RE.sub(" ", text)
    text = _NON_ASCII_RE.sub(" ", text)
    text = _PUNCT_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    text = text[:MAX_HEADLINE_CHARS]
    return text


def clean_series(series: pd.Series) -> pd.Series:
    """Apply clean_headline to every element of a pandas Series."""
    return series.fillna("").astype(str).map(clean_headline)


def tokenise(text: str) -> list[str]:
    """Very simple whitespace tokeniser with extra stop-word removal.

    Used for bag-of-words diagnostics; not needed for VADER/FinBERT scoring.
    """
    tokens = text.split()
    return [t for t in tokens if t not in _EXTRA_STOPS and len(t) > 1]
