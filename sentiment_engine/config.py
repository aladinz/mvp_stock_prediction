"""
sentiment_engine/config.py
==========================
All configuration for the sentiment engine.

Imports nothing from src/ or sentiment_engine/ – safe to import anywhere.
"""

from __future__ import annotations

from pathlib import Path

# ── Project root ──────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent


# ── Raw headline CSV schema ───────────────────────────────────────────────────
# Input CSVs in data/news/ must contain at least these columns.
NEWS_REQUIRED_COLS: list[str] = ["date", "ticker", "headline"]

# Optional columns (enriched sources may supply them)
NEWS_OPTIONAL_COLS: list[str] = ["source", "url", "score_override"]


# ── Tickers universe ─────────────────────────────────────────────────────────
# Loaded dynamically from stock_prediction_list.txt (project root) when present;
# falls back to the built-in list below.
_TICKER_FILE = ROOT / "stock_prediction_list.txt"
_DEFAULT_TICKERS: list[str] = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META",
    "TSLA", "NVDA", "JPM", "JNJ", "V",
]

def _load_tickers() -> list[str]:
    """Load tickers from stock_prediction_list.txt, or return built-in defaults."""
    if _TICKER_FILE.exists():
        tickers = [
            line.strip().upper()
            for line in _TICKER_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if tickers:
            return tickers
    return list(_DEFAULT_TICKERS)

TICKERS: list[str] = _load_tickers()


# ── Time-split boundaries ─────────────────────────────────────────────────────
# Aligned to the date range covered by data/raw/*.csv price files.
TRAIN_START: str = "2025-10-13"
TRAIN_END:   str = "2026-01-30"   # last day *inclusive* in training set
TEST_START:  str = "2026-02-01"   # first day in held-out test set


# ── Text cleaning ─────────────────────────────────────────────────────────────
MAX_HEADLINE_CHARS: int = 512   # truncate before embedding / scoring
STOP_WORDS_EXTRA: list[str] = [
    "says", "said", "report", "reports", "reported",
    "according", "amid", "after", "before",
]


# ── Sentiment scoring ─────────────────────────────────────────────────────────
# VADER is always available (pure Python).
# FinBERT is used when transformers + torch are installed.
VADER_AVAILABLE: bool = True    # standard NLTK – always try
FINBERT_MODEL_NAME: str = "ProsusAI/finbert"
FINBERT_BATCH_SIZE: int = 32
FINBERT_MAX_LENGTH: int = 128   # token limit for the model


# ── Aggregation ───────────────────────────────────────────────────────────────
# Rolling windows (trading days) for computing sentiment momentum
# Index 0 = short window (3d), index 1 = long window (5d)
SENTIMENT_WINDOWS: list[int] = [3, 5]

# Minimum headlines per ticker-day to include that row (avoid 1-headline noise)
MIN_HEADLINES_PER_DAY: int = 1


# ── Model ─────────────────────────────────────────────────────────────────────
FEATURE_COLS: list[str] = [
    # VADER-based (always present)
    "vader_mean",
    "vader_std",
    "vader_pos_ratio",
    "vader_neg_ratio",
    "headline_count",
    # Rolling windows
    "vader_mean_3d",
    "vader_mean_5d",
    "vader_momentum_3d",   # vader_mean – vader_mean_3d
    # FinBERT-based (set to NaN when FinBERT unavailable; imputed before training)
    "finbert_pos_mean",
    "finbert_neg_mean",
    "finbert_neu_mean",
]

# Target: 1 = next-day price up, 0 = down (joined from price data)
TARGET_COL: str = "target"

# Logistic Regression params
LR_PARAMS: dict = {
    "C": 1.0,
    "max_iter": 500,
    "solver": "lbfgs",
    "random_state": 42,
}

# LightGBM params (used when lightgbm is installed)
LGBM_PARAMS: dict = {
    "n_estimators": 200,
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 10,
    "random_state": 42,
    "verbose": -1,
}


# ── Paths ─────────────────────────────────────────────────────────────────────
NEWS_RAW_DIR:       Path = ROOT / "data" / "news"
PRICE_RAW_DIR:      Path = ROOT / "data" / "raw"
MODEL_DIR:          Path = ROOT / "models" / "sentiment"
DASHBOARD_DATA_DIR: Path = ROOT / "dashboard" / "data"

# Output CSV names
SENTIMENT_PREDICTIONS_CSV:  str = "sentiment_predictions.csv"
SENTIMENT_METRICS_CSV:       str = "sentiment_metrics.csv"
SENTIMENT_SNAPSHOT_CSV:      str = "sentiment_feature_snapshot.csv"

# Convenience full paths used by export_results.py
PREDICTIONS_CSV_PATH: Path = DASHBOARD_DATA_DIR / SENTIMENT_PREDICTIONS_CSV
METRICS_CSV_PATH:     Path = DASHBOARD_DATA_DIR / SENTIMENT_METRICS_CSV
SNAPSHOT_CSV_PATH:    Path = DASHBOARD_DATA_DIR / SENTIMENT_SNAPSHOT_CSV


# ── Signal thresholds (prob_up boundaries) ────────────────────────────────────
# List of (label, min_prob_up); sorted descending in predict_sentiment.py
SIGNAL_THRESHOLDS: list[tuple[str, float]] = [
    ("Strong Buy",  0.70),
    ("Buy",         0.60),
    ("Watch",       0.45),
    ("Sell",        0.30),
    ("Strong Sell", 0.00),
]
