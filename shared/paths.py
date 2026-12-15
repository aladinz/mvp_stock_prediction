"""
shared/paths.py
===============
Centralised, project-root-relative Path constants.

Both engines (src/ and sentiment_engine/) import from here so that
paths never drift between modules.

Usage
-----
    from shared.paths import PATHS, load_ticker_list
    raw_news = PATHS.news_raw / "headlines_2026-03-11.csv"
    tickers  = load_ticker_list(default=["AAPL", "MSFT"])
"""

from pathlib import Path

# Project root = two levels up from this file (shared/paths.py)
ROOT = Path(__file__).resolve().parent.parent

# Path to the optional user-supplied ticker file
TICKER_LIST_FILE = ROOT / "stock_prediction_list.txt"


def load_ticker_list(default: list[str]) -> list[str]:
    """Return tickers from *stock_prediction_list.txt* if it exists.

    The file is expected to have one ticker per line; lines that are
    blank or start with ``#`` are ignored.  Falls back to *default*
    when the file is absent or contains no valid entries.
    """
    if TICKER_LIST_FILE.exists():
        tickers = [
            line.strip().upper()
            for line in TICKER_LIST_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if tickers:
            return tickers
    return list(default)


class _Paths:
    # ── Raw data ─────────────────────────────────────────────────────────
    data_root:      Path = ROOT / "data"
    price_raw:      Path = ROOT / "data" / "raw"
    news_raw:       Path = ROOT / "data" / "news"
    predictions:    Path = ROOT / "data" / "predictions"

    # ── Models ───────────────────────────────────────────────────────────
    models_root:        Path = ROOT / "models"
    price_model:        Path = ROOT / "models" / "saved"
    sentiment_model:    Path = ROOT / "models" / "sentiment"

    # ── Dashboard outputs ────────────────────────────────────────────────
    dashboard_data: Path = ROOT / "dashboard" / "data"

    # Dashboard CSV names (sentiment engine outputs)
    sentiment_predictions:  Path = ROOT / "dashboard" / "data" / "sentiment_predictions.csv"
    sentiment_metrics:       Path = ROOT / "dashboard" / "data" / "sentiment_metrics.csv"
    sentiment_snapshot:      Path = ROOT / "dashboard" / "data" / "sentiment_feature_snapshot.csv"

    # ── Logs ─────────────────────────────────────────────────────────────
    logs: Path = ROOT / "logs"

    def ensure_dirs(self) -> None:
        """Create all standard directories if they don't exist."""
        for attr in vars(self.__class__):
            val = getattr(self, attr)
            if isinstance(val, Path) and not val.suffix:  # skip named files
                val.mkdir(parents=True, exist_ok=True)


PATHS = _Paths()
