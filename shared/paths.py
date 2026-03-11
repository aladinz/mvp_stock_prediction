"""
shared/paths.py
===============
Centralised, project-root-relative Path constants.

Both engines (src/ and sentiment_engine/) import from here so that
paths never drift between modules.

Usage
-----
    from shared.paths import PATHS
    raw_news = PATHS.news_raw / "headlines_2026-03-11.csv"
"""

from pathlib import Path

# Project root = two levels up from this file (shared/paths.py)
ROOT = Path(__file__).resolve().parent.parent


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
