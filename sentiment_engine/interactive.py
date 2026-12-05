"""Recent Yahoo Finance headline sentiment, separate from price prediction."""

import logging
from datetime import datetime, timedelta, timezone

import yfinance as yf

from sentiment_engine.sentiment_features import HAS_VADER, score_vader
from sentiment_engine.text_cleaning import clean_headline
from shared.validation import normalize_yahoo_ticker

logger = logging.getLogger(__name__)
NEWS_WINDOW_DAYS = 7


def score_headlines(headlines: list[str]):
    """Score cleaned headlines with the active sentiment backend."""
    return score_vader([clean_headline(title) for title in headlines])


def recent_sentiment(ticker: str) -> dict:
    """Score recent, timestamped Yahoo headlines for a ticker using VADER."""
    ticker = normalize_yahoo_ticker(ticker)
    if not HAS_VADER:
        raise RuntimeError("VADER is not installed; install the project requirements.")
    try:
        news = yf.Ticker(ticker).get_news(count=25)
    except Exception as exc:
        logger.exception("Yahoo Finance news request failed for %s", ticker)
        raise RuntimeError("Yahoo Finance news request failed; try again later.") from exc
    if not isinstance(news, list):
        raise RuntimeError("Yahoo Finance returned an unexpected news response.")

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=NEWS_WINDOW_DAYS)
    headlines = []
    seen = set()
    for item in news[:25]:
        if not isinstance(item, dict):
            continue
        content = item.get("content", item)
        if not isinstance(content, dict):
            continue
        title = content.get("title")
        published = content.get("pubDate") or content.get("providerPublishTime")
        if not isinstance(title, str) or not title.strip() or not published:
            continue
        try:
            if isinstance(published, (int, float)):
                timestamp = datetime.fromtimestamp(published, tz=timezone.utc)
            elif isinstance(published, str):
                timestamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    continue
                timestamp = timestamp.astimezone(timezone.utc)
            else:
                continue
        except (ValueError, OverflowError, OSError):
            continue
        if not cutoff <= timestamp <= now:
            continue
        identity = title.strip().casefold()
        if identity in seen:
            continue
        seen.add(identity)
        headlines.append((title, timestamp))

    if not headlines:
        raise ValueError(f"No timestamped Yahoo Finance headlines in the past {NEWS_WINDOW_DAYS} days for {ticker}.")

    scores = score_headlines([title for title, _ in headlines])
    mean = float(scores["vader_compound"].mean())
    midpoint = now - timedelta(days=NEWS_WINDOW_DAYS / 2)
    newer = [float(scores["vader_compound"].iloc[i]) for i, (_, timestamp) in enumerate(headlines) if timestamp >= midpoint]
    older = [float(scores["vader_compound"].iloc[i]) for i, (_, timestamp) in enumerate(headlines) if timestamp < midpoint]
    change = sum(newer) / len(newer) - sum(older) / len(older) if newer and older else None
    return {
        "ticker": ticker,
        "headline_count": len(headlines),
        "window_days": NEWS_WINDOW_DAYS,
        "latest_published": max(timestamp for _, timestamp in headlines).isoformat(),
        "fetched_at": now.isoformat(),
        "score": mean,
        "sentiment": "positive" if mean >= 0.05 else "negative" if mean <= -0.05 else "neutral",
        "trend": (
            "unavailable" if change is None else "improving" if change >= 0.05
            else "declining" if change <= -0.05 else "stable"
        ),
        "trend_change": change,
        "scorer": "VADER",
    }
