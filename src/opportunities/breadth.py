"""S&P 500 proxy breadth from dated IVV holdings and Yahoo daily closes."""

import csv
import io
import math
import re
import threading
from datetime import date, datetime, timedelta
from urllib.error import URLError
from urllib.request import Request, urlopen

import pandas as pd
import yfinance as yf

HOLDINGS_URL = "https://www.ishares.com/us/products/239726/fund/latest-holdings.csv"
_lock = threading.Lock()
_cache: dict | None = None


def parse_holdings(text: str, as_of: str) -> tuple[str, list[str], list[str]]:
    rows = list(csv.reader(io.StringIO(text)))
    holding_date = None
    header_index = None
    for index, row in enumerate(rows):
        if row and row[0].strip("\ufeff ") == "Fund Holdings as of" and len(row) > 1:
            try:
                holding_date = datetime.strptime(row[1].strip(), "%b %d, %Y").date()
            except ValueError as exc:
                raise ValueError("Invalid IVV holdings date.") from exc
        if row and row[0].strip("\ufeff ") == "Ticker":
            header_index = index
            break
    if holding_date is None or header_index is None:
        raise ValueError("IVV holdings date or ticker table unavailable.")
    market_date = date.fromisoformat(as_of)
    if holding_date > market_date or (market_date - holding_date).days > 7:
        raise ValueError(f"IVV holdings date {holding_date} is not current for market date {market_date}.")
    header = rows[header_index]
    if "Type" not in header or "Exchange" not in header:
        raise ValueError("IVV holdings asset types or exchanges unavailable.")
    symbols = []
    excluded = []
    for row in rows[header_index + 1:]:
        if not row:
            break
        if len(row) != len(header):
            raise ValueError("IVV holdings contain an incomplete data row.")
        item = dict(zip(header, row))
        if item["Type"].strip().upper() != "EQUITY":
            continue
        symbol = re.sub(r"[ .]+", "-", item["Ticker"].strip().upper())
        if not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)?", symbol):
            raise ValueError(f"Unsupported IVV equity ticker: {symbol}.")
        exchange = item["Exchange"].strip().upper()
        if not exchange:
            raise ValueError(f"IVV exchange unavailable for {symbol}.")
        if exchange == "NO MARKET (E.G. UNLISTED)":
            excluded.append(symbol)
        else:
            symbols.append(symbol)
    all_symbols = symbols + excluded
    if not 490 <= len(symbols) or len(all_symbols) > 550 or len(set(all_symbols)) != len(all_symbols):
        raise ValueError("IVV holdings equity list is incomplete or contains duplicate symbols.")
    return holding_date.isoformat(), symbols, excluded


def calculate_breadth(symbols: list[str], batches: list[pd.DataFrame], as_of: str) -> dict:
    above = 0
    covered = 0
    for symbol in symbols:
        frame = next((batch for batch in batches if isinstance(batch.columns, pd.MultiIndex)
                      and symbol in batch.columns.get_level_values(0)), None)
        if frame is None or (symbol, "Close") not in frame.columns or ("SPY", "Close") not in frame.columns:
            continue
        spy = frame[("SPY", "Close")].dropna()
        if len(spy) < 50 or spy.index[-1].date().isoformat() != as_of:
            continue
        dates = spy.index[-50:]
        close = frame[(symbol, "Close")].reindex(dates)
        if len(close) != 50 or not all(math.isfinite(float(value)) and value > 0 for value in close):
            continue
        covered += 1
        above += int(close.iloc[-1] > close.mean())
    total = len(symbols)
    missing = total - covered
    percentage = 100 * above / covered if covered else None
    decisive = above > total / 2 or above + missing <= total / 2
    usable = covered >= math.ceil(total * 0.95) and decisive
    reason = None
    if not usable:
        reason = "Insufficient coverage or missing stocks could change the 50% breadth check."
    return {"percent": percentage, "usable": usable, "covered": covered, "total": total,
            "above": above, "reason": reason}


def load_breadth(market: dict) -> dict:
    global _cache
    with _lock:
        if _cache is not None and _cache["snapshot_id"] == market["snapshot_id"]:
            return _cache.copy()
        try:
            request = Request(HOLDINGS_URL, headers={"User-Agent": "StockPredictionEngine/1.0"})
            with urlopen(request, timeout=20) as response:
                content = response.read(1_000_001)
        except (URLError, OSError) as exc:
            raise RuntimeError(f"Could not download IVV holdings: {exc}") from exc
        if len(content) > 1_000_000:
            raise ValueError("IVV holdings response is unexpectedly large.")
        try:
            holdings_date, symbols, excluded = parse_holdings(content.decode("utf-8-sig"), market["as_of"])
        except UnicodeDecodeError as exc:
            raise ValueError("IVV holdings response is not valid UTF-8.") from exc
        today = date.today()
        start = (today - timedelta(days=120)).isoformat()
        end = (today + timedelta(days=1)).isoformat()
        batches = []
        for offset in range(0, len(symbols), 100):
            tickers = list(dict.fromkeys(["SPY", *symbols[offset:offset + 100]]))
            batches.append(yf.download(tickers, start=start, end=end, progress=False, auto_adjust=True,
                                       group_by="ticker", threads=8, timeout=15))
        result = calculate_breadth(symbols, batches, market["as_of"])
        result.update(snapshot_id=market["snapshot_id"], as_of=market["as_of"], holdings_date=holdings_date,
                      excluded_unlisted=excluded)
        if result["usable"]:
            _cache = result
        return result.copy()
