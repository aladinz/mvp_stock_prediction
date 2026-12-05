"""Fetch current opportunity inputs and produce one auditable snapshot."""

import logging
import sqlite3
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import yfinance as yf
from yfinance.exceptions import YFException

from sentiment_engine.interactive import recent_sentiment
from shared.validation import normalize_yahoo_ticker
from src.evaluation.interactive_history import save_evaluation
from src.ingestion.fetcher import DataFetcher
from src.models.interactive import forecast_history
from src.opportunities.decision import coach_insight, decision_context, suggest_chart_pattern
from src.opportunities.history import read_history, save_snapshot, settle_pending
from src.opportunities.market import SECTOR_ETFS, market_intelligence
from src.opportunities.scoring import market_regime, technical_factors, trade_score

logger = logging.getLogger(__name__)
_market_lock = threading.Lock()
_market_snapshot: dict | None = None
SECTOR_PROXY_ALIASES = {
    "technology": "XLK", "healthcare": "XLV", "financial services": "XLF",
    "financials": "XLF", "industrials": "XLI", "energy": "XLE",
    "consumer cyclical": "XLY", "consumer discretionary": "XLY",
    "consumer defensive": "XLP", "consumer staples": "XLP", "utilities": "XLU",
    "real estate": "XLRE", "communication services": "XLC", "basic materials": "XLB",
    "materials": "XLB",
}


def refresh_market(raw_path: str) -> dict:
    """Fetch a single shared market snapshot for a watchlist calculation."""
    fetcher = DataFetcher(raw_path)
    today = date.today()
    start = (today - timedelta(days=550)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    prices = {symbol: fetcher.fetch_ticker(symbol, start, end) for symbol in ("SPY", "QQQ", "^VIX")}
    if any(frame.empty for frame in prices.values()):
        raise ValueError("SPY, QQQ or VIX price history is unavailable.")
    market = market_regime(prices["SPY"], prices["QQQ"], prices["^VIX"])
    market["snapshot_id"] = uuid4().hex
    market["computed_at"] = datetime.now(timezone.utc).isoformat()
    global _market_snapshot
    with _market_lock:
        _market_snapshot = market
    return market.copy()


def _market_for_id(snapshot_id: str) -> dict:
    with _market_lock:
        if _market_snapshot is None or _market_snapshot["snapshot_id"] != snapshot_id:
            raise ValueError("Market snapshot has expired; refresh the watchlist.")
        return _market_snapshot.copy()


def refresh_market_intelligence(raw_path: str, snapshot_id: str) -> dict:
    market = _market_for_id(snapshot_id)
    fetcher = DataFetcher(raw_path)
    today = date.today()
    start = (today - timedelta(days=550)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    symbols = {"QQQ", "IWM", *(symbol for group in SECTOR_ETFS.values() for symbol in group)}
    prices = {symbol: fetcher.fetch_ticker(symbol, start, end) for symbol in sorted(symbols)}
    return market_intelligence(market, prices)


def refresh_validation_breadth(snapshot_id: str) -> dict:
    from src.opportunities.breadth import load_breadth

    market = _market_for_id(snapshot_id)
    result = load_breadth(market)
    _market_for_id(snapshot_id)
    return result


def validate_candidate_trade(ticker: str, snapshot_id: str, inputs: dict, raw_path: str) -> dict:
    """Fetch only public symbols; account and trade inputs remain local and unpersisted."""
    from src.opportunities.validation import SECTOR_PROXIES, validate_trade

    ticker = normalize_yahoo_ticker(ticker)
    market = _market_for_id(snapshot_id)
    validate_trade(ticker, market, {}, inputs)
    today = date.today()
    fetcher = DataFetcher(raw_path)
    start = (today - timedelta(days=550)).isoformat()
    end = (today + timedelta(days=1)).isoformat()
    symbols = {ticker, "SPY", "QQQ", *SECTOR_PROXIES}
    prices = {symbol: fetcher.fetch_ticker(symbol, start, end) for symbol in sorted(symbols)}
    _market_for_id(snapshot_id)
    return validate_trade(ticker, market, prices, inputs)


def ticker_metadata(ticker: str) -> dict:
    """Fetch sector and exchange without inventing unknown values."""
    try:
        info = yf.Ticker(ticker).get_info()
    except (YFException, OSError, ValueError) as exc:
        logger.warning("Metadata unavailable for %s: %s", ticker, exc)
        return {"sector": None, "industry": None, "sector_proxy": None, "exchange": None,
                "warning": "Sector, industry and exchange metadata unavailable."}
    if not isinstance(info, dict):
        raise ValueError("Yahoo Finance returned invalid ticker metadata.")
    sector, industry, exchange = info.get("sector"), info.get("industry"), info.get("exchange")
    proxy = None
    if isinstance(industry, str) and "semiconductor" in industry.casefold():
        proxy = "SMH"
    elif ticker in SECTOR_PROXY_ALIASES.values() or ticker == "SMH":
        proxy = ticker
    elif isinstance(sector, str):
        proxy = SECTOR_PROXY_ALIASES.get(sector.strip().casefold())
    earnings = info.get("earningsTimestampStart") or info.get("earningsTimestamp")
    try:
        earnings_date = datetime.fromtimestamp(earnings, timezone.utc).date().isoformat() if isinstance(earnings, (int, float)) else None
    except (ValueError, OverflowError, OSError):
        earnings_date = None
    return {
        "sector": sector if isinstance(sector, str) and sector else None,
        "industry": industry if isinstance(industry, str) and industry else None,
        "sector_proxy": proxy,
        "exchange": exchange if isinstance(exchange, str) and exchange else None,
        "earnings_date": earnings_date,
        "warning": None if sector and exchange else "Sector or exchange metadata unavailable.",
    }


def calculate_candidate(
    ticker: str, horizon: int, snapshot_id: str, config: dict,
    history_path: Path, evaluation_path: Path,
) -> dict:
    """Calculate one ticker using the same market snapshot as its watchlist."""
    ticker = normalize_yahoo_ticker(ticker)
    if horizon not in (5, 10, 21):
        raise ValueError("Ranking horizon must be 5, 10 or 21 trading days.")
    market = _market_for_id(snapshot_id)
    today = date.today()
    prices = DataFetcher(config["data"]["raw_path"]).fetch_ticker(
        ticker, (today - timedelta(days=5 * 366)).isoformat(),
        (today + timedelta(days=1)).isoformat(),
    )
    if prices.empty:
        raise ValueError(f"No price history found for {ticker}.")
    prices = prices.sort_index()
    factors = technical_factors(prices, market)
    forecast = forecast_history(ticker, prices, config)
    model = next(row for row in forecast["forecasts"] if row["trading_days"] == horizon)
    try:
        sentiment = recent_sentiment(ticker)
    except (ValueError, RuntimeError) as exc:
        sentiment = {"error": str(exc)}
    score = None if "error" in sentiment else trade_score(factors, model["prob_up"], sentiment["score"])
    metadata = ticker_metadata(ticker)
    candidate = {
        "ticker": ticker, "horizon": horizon, "as_of": factors["as_of"],
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "market": market, "factors": factors, "forecast": forecast,
        "model_score": model["prob_up"], "sentiment": sentiment, "metadata": metadata,
        "trade_score": score,
    }
    candidate["decision"] = decision_context(candidate)
    candidate["decision"]["pattern_hint"] = suggest_chart_pattern(prices)
    try:
        settle_pending(history_path, ticker, prices)
        candidate["coach"] = coach_insight(candidate, read_history(history_path))
        candidate["snapshot_id"] = save_snapshot(history_path, candidate)
        save_evaluation(evaluation_path, forecast)
    except (sqlite3.Error, OSError, ValueError) as exc:
        logger.exception("Could not save opportunity history for %s", ticker)
        raise RuntimeError(f"Could not update opportunity history for {ticker}: {exc}") from exc
    return candidate
