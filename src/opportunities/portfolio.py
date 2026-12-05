"""Local-only holdings storage and informational portfolio context."""

import json
import math
import os
import tempfile
import threading
from datetime import date
from pathlib import Path
from uuid import uuid4

import pandas as pd

from shared.validation import normalize_yahoo_ticker
from src.ingestion.fetcher import DataFetcher

ACCOUNT_TYPES = {"Roth IRA", "Taxable Brokerage", "Cash"}
ASSET_CLASSES = {"ETF", "Individual Stock", "Bond ETF", "Gold ETF", "Cash"}
_lock = threading.Lock()


def _number(value, name: str, minimum: float = 0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < minimum:
        raise ValueError(f"{name} must be a finite number of at least {minimum}.")
    return float(value)


def _holding(data: dict, holding_id: str | None = None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("A holding object is required.")
    asset = data.get("asset_class")
    account = data.get("account_type")
    if not isinstance(asset, str) or not isinstance(account, str) or asset not in ASSET_CLASSES or account not in ACCOUNT_TYPES:
        raise ValueError("Invalid asset class or account type.")
    raw_ticker = data.get("ticker")
    if not isinstance(raw_ticker, str):
        raise ValueError("A ticker is required; use CASH for cash holdings.")
    ticker = normalize_yahoo_ticker(raw_ticker)
    if asset == "Cash" and ticker != "CASH":
        raise ValueError("Use CASH as the ticker for cash holdings.")
    shares = _number(data.get("shares"), "Shares")
    if asset != "Cash" and shares <= 0:
        raise ValueError("Shares must be positive for non-cash holdings.")
    market_value = _number(data.get("market_value"), "Market value")
    cost = data.get("cost_basis")
    if cost is not None:
        cost = _number(cost, "Cost basis")
    sector, industry = data.get("sector", ""), data.get("industry", "")
    if not isinstance(sector, str) or not isinstance(industry, str) or len(sector) > 80 or len(industry) > 80:
        raise ValueError("Sector and industry must be text of at most 80 characters.")
    if not sector.strip():
        raise ValueError("Sector is required; enter Unknown or Cash if appropriate.")
    added = data.get("date_added")
    try:
        if date.fromisoformat(added).isoformat() != added:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Date added must be an ISO date (YYYY-MM-DD).") from None
    raw_underlyings = data.get("underlyings", [])
    if not isinstance(raw_underlyings, list) or len(raw_underlyings) > 100 or any(not isinstance(item, str) for item in raw_underlyings):
        raise ValueError("ETF constituents must be a list of at most 100 ticker symbols.")
    if raw_underlyings and asset not in ("ETF", "Bond ETF", "Gold ETF"):
        raise ValueError("Only ETF holdings can have constituent tickers.")
    underlyings = sorted({normalize_yahoo_ticker(item) for item in raw_underlyings})
    return {
        "id": holding_id or uuid4().hex, "ticker": ticker, "shares": shares, "market_value": market_value,
        "cost_basis": cost, "account_type": account, "asset_class": asset,
        "sector": sector.strip(), "industry": industry.strip(), "date_added": added,
        "underlyings": underlyings,
    }


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as file:
        data = json.load(file)
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("holdings"), list):
        raise ValueError("Portfolio JSON has an unsupported format.")
    result = []
    for row in data["holdings"]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
            raise ValueError("Portfolio JSON contains an invalid holding ID.")
        result.append(_holding(row, row["id"]))
    if len({row["id"] for row in result}) != len(result):
        raise ValueError("Portfolio JSON contains duplicate holding IDs.")
    return result


def read_portfolio(path: Path) -> list[dict]:
    with _lock:
        return _read(path)


def _write(path: Path, holdings: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
            name = file.name
            json.dump({"version": 1, "holdings": holdings}, file, indent=2, allow_nan=False)
            file.write("\n")
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def save_holding(path: Path, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("A holding object is required.")
    with _lock:
        rows = _read(path)
        holding_id = data.get("id")
        if holding_id is not None and (not isinstance(holding_id, str) or not any(row["id"] == holding_id for row in rows)):
            raise ValueError("Holding not found.")
        row = _holding(data, holding_id)
        rows = [item for item in rows if item["id"] != row["id"]]
        rows.append(row)
        _write(path, rows)
        return row


def delete_holding(path: Path, holding_id: str) -> None:
    with _lock:
        rows = _read(path)
        remaining = [row for row in rows if row["id"] != holding_id]
        if len(remaining) == len(rows):
            raise ValueError("Holding not found.")
        _write(path, remaining)


def portfolio_context(holdings: list[dict], raw_path: str, candidate: str = "", candidate_sector: str = "") -> dict:
    """Use only local cached prices; never download prices for holdings."""
    total = sum(row["market_value"] for row in holdings)
    sectors: dict[str, float] = {}
    industries: dict[str, float] = {}
    for row in holdings:
        sector = row["sector"] or "Unknown"
        sectors[sector] = sectors.get(sector, 0) + row["market_value"]
        if row["industry"]:
            industries[row["industry"]] = industries.get(row["industry"], 0) + row["market_value"]

    def exposures(groups: dict[str, float]) -> list[dict]:
        return sorted([{
            "name": name, "value": value, "fraction": value / total if total else None,
            "level": "Unavailable" if not total else "High" if value / total >= 0.4 else "Moderate" if value / total >= 0.2 else "Low",
        } for name, value in groups.items()], key=lambda row: -row["value"])

    duplicates = sorted({row["ticker"] for row in holdings if sum(other["ticker"] == row["ticker"] for other in holdings) > 1})
    pairs = []
    for index, left in enumerate(holdings):
        left_set = set(left["underlyings"]) if left["asset_class"] in ("ETF", "Bond ETF", "Gold ETF") else {left["ticker"]}
        for right in holdings[index + 1:]:
            right_set = set(right["underlyings"]) if right["asset_class"] in ("ETF", "Bond ETF", "Gold ETF") else {right["ticker"]}
            overlap = sorted(left_set & right_set)
            if overlap:
                pairs.append({"left": left["ticker"], "right": right["ticker"], "constituents": overlap})

    tickers = sorted({row["ticker"] for row in holdings if row["asset_class"] != "Cash"} | ({normalize_yahoo_ticker(candidate)} if candidate else set()))
    fetcher = DataFetcher(raw_path)
    returns = {}
    missing = []
    for ticker in tickers:
        try:
            frame = fetcher.load_raw(ticker)
            if frame.empty or "close" not in frame or frame.index.has_duplicates:
                missing.append(ticker)
                continue
            series = pd.to_numeric(frame["close"], errors="coerce").sort_index()
            returns[ticker] = series.where(series > 0).pct_change(fill_method=None).dropna()
        except (OSError, ValueError, pd.errors.ParserError):
            missing.append(ticker)
    correlations, unavailable_pairs = [], []
    for index, left in enumerate(tickers):
        for right in tickers[index + 1:]:
            if left not in returns or right not in returns:
                unavailable_pairs.append({"left": left, "right": right, "reason": "Local price history unavailable"})
                continue
            aligned = pd.concat([returns[left], returns[right]], axis=1, join="inner").dropna().tail(60)
            if len(aligned) < 30:
                unavailable_pairs.append({"left": left, "right": right, "reason": "Fewer than 30 aligned returns"})
                continue
            correlation = float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1]))
            if not math.isfinite(correlation):
                unavailable_pairs.append({"left": left, "right": right, "reason": "Correlation undefined"})
                continue
            if math.isfinite(correlation) and correlation >= 0.75:
                correlations.append({"left": left, "right": right, "correlation": correlation,
                                     "samples": len(aligned), "as_of": aligned.index[-1].date().isoformat()})
    return {
        "total_market_value": total, "sectors": exposures(sectors), "industries": exposures(industries),
        "duplicates": duplicates, "etf_overlaps": pairs, "correlations": correlations,
        "price_data_unavailable": missing, "correlation_unavailable": unavailable_pairs,
        "candidate_held": any(row["ticker"] == candidate for row in holdings) if candidate else False,
        "candidate_sector": candidate_sector,
        "candidate_sector_exposure": next((row for row in exposures(sectors) if candidate_sector and row["name"].casefold() == candidate_sector.casefold()), None),
        "candidate_etf_overlap": [row["ticker"] for row in holdings if candidate and candidate in row["underlyings"]],
    }
