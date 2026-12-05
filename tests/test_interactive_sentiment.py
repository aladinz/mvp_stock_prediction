from datetime import datetime, timedelta, timezone

import pytest

from sentiment_engine import interactive


def test_recent_news_is_deduplicated_and_restricted_to_valid_timestamps(monkeypatch):
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(days=8)).isoformat()
    future = (now + timedelta(days=1)).isoformat()
    news = [
        {"content": {"title": "Company reports excellent growth", "pubDate": recent}},
        {"content": {"title": "Company reports excellent growth", "pubDate": recent}},
        {"content": {"title": "Older loss", "pubDate": old}},
        {"content": {"title": "Future loss", "pubDate": future}},
        {"content": {"title": "Undated loss"}},
        {"content": {"title": "Naive timestamp loss", "pubDate": "2026-01-01T10:00:00"}},
    ]

    class Ticker:
        def __init__(self, symbol):
            assert symbol == "TEST"

        def get_news(self, count):
            assert count == 25
            return news

    monkeypatch.setattr(interactive.yf, "Ticker", Ticker)
    result = interactive.recent_sentiment(" test ")
    assert result["ticker"] == "TEST"
    assert result["headline_count"] == 1
    assert result["latest_published"] == recent
    assert result["score"] > 0
    assert result["sentiment"] == "positive"


def test_no_recent_news_and_invalid_ticker_are_reported(monkeypatch):
    class Ticker:
        def __init__(self, symbol):
            pass

        def get_news(self, count):
            return [{"content": {"title": "No timestamp"}}]

    monkeypatch.setattr(interactive.yf, "Ticker", Ticker)
    with pytest.raises(ValueError, match="No timestamped"):
        interactive.recent_sentiment("TEST")
    with pytest.raises(ValueError, match="valid Yahoo Finance"):
        interactive.recent_sentiment("../BAD")


def test_news_provider_failure_is_reported(monkeypatch):
    class Ticker:
        def __init__(self, symbol):
            pass

        def get_news(self, count):
            raise OSError("provider unavailable")

    monkeypatch.setattr(interactive.yf, "Ticker", Ticker)
    with pytest.raises(RuntimeError, match="Yahoo Finance news request failed"):
        interactive.recent_sentiment("TEST")
