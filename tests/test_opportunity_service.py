import numpy as np
import pandas as pd

from src.opportunities import service
from src.opportunities.history import read_history


def test_candidate_is_unranked_when_news_unavailable(monkeypatch, tmp_path):
    dates = pd.date_range("2025-01-01", periods=300, freq="B")
    close = np.linspace(100, 160, len(dates))
    prices = pd.DataFrame({
        "open": close, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": np.full(len(dates), 1000.0),
    }, index=dates)
    market = {
        "snapshot_id": "test", "as_of": dates[-1].date().isoformat(),
        "regime": "BULL", "spy_return_20d": 0.01, "qqq_return_20d": 0.02,
    }

    class Fetcher:
        def __init__(self, path):
            pass

        def fetch_ticker(self, *args):
            return prices

    def missing_news(ticker):
        raise ValueError("No recent headlines.")

    monkeypatch.setattr(service, "_market_snapshot", market)
    monkeypatch.setattr(service, "DataFetcher", Fetcher)
    monkeypatch.setattr(service, "forecast_history", lambda *args: {
        "forecasts": [{"trading_days": day, "prob_up": 0.6} for day in (1, 5, 10, 21)],
    })
    monkeypatch.setattr(service, "recent_sentiment", missing_news)
    monkeypatch.setattr(service, "ticker_metadata", lambda ticker: {"sector": "Tech", "exchange": "NMS"})
    monkeypatch.setattr(service, "save_evaluation", lambda *args: None)
    path = tmp_path / "history.sqlite"
    result = service.calculate_candidate("TEST", 5, "test", {"data": {"raw_path": str(tmp_path)}}, path, path)
    assert result["trade_score"] is None
    assert result["sentiment"]["error"] == "No recent headlines."
    assert read_history(path)[0]["score"] is None


def test_ticker_metadata_selects_sector_and_semiconductor_proxies(monkeypatch):
    records = {
        "NVDA": {"sector": "Technology", "industry": "Semiconductors", "exchange": "NMS"},
        "JPM": {"sector": "Financial Services", "industry": "Banks - Diversified", "exchange": "NYQ"},
        "SMH": {"sector": None, "industry": None, "exchange": "PCX"},
    }
    monkeypatch.setattr(service.yf, "Ticker", lambda ticker: type("Ticker", (), {
        "get_info": lambda self: records[ticker],
    })())
    assert service.ticker_metadata("NVDA")["sector_proxy"] == "SMH"
    assert service.ticker_metadata("JPM")["sector_proxy"] == "XLF"
    assert service.ticker_metadata("SMH")["sector_proxy"] == "SMH"
