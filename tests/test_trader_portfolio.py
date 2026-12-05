import json

import numpy as np
import pandas as pd
import pytest

from src.opportunities.portfolio import delete_holding, portfolio_context, read_portfolio, save_holding


def holding(ticker="NVDA", **changes):
    return {
        "ticker": ticker, "shares": 2, "market_value": 400, "cost_basis": None,
        "account_type": "Roth IRA", "asset_class": "Individual Stock",
        "sector": "Technology", "industry": "Semiconductors", "date_added": "2026-12-05", "underlyings": [],
        **changes,
    }


def test_portfolio_local_round_trip_and_validation(tmp_path):
    path = tmp_path / "portfolio.json"
    first = save_holding(path, holding())
    assert json.loads(path.read_text())["version"] == 1
    assert read_portfolio(path) == [first]
    edited = save_holding(path, {**first, "market_value": 500})
    assert read_portfolio(path)[0]["market_value"] == 500
    with pytest.raises(ValueError, match="Shares"):
        save_holding(path, holding(shares=-1))
    with pytest.raises(ValueError, match="asset class"):
        save_holding(path, holding(asset_class=[]))
    with pytest.raises(ValueError, match="Date added"):
        save_holding(path, holding(date_added="20261205"))
    with pytest.raises(ValueError, match="Holding not found"):
        delete_holding(path, "missing")
    delete_holding(path, edited["id"])
    assert read_portfolio(path) == []


def test_portfolio_exposure_and_overlap_use_only_user_data_and_local_prices(tmp_path, monkeypatch):
    from src.ingestion.fetcher import DataFetcher
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: pytest.fail("No network allowed for holdings"))
    dates = pd.date_range("2026-01-01", periods=100, freq="B")
    dates.name = "date"
    close = np.exp(np.cumsum(np.sin(np.arange(100)) / 100 + 0.001)) * 100
    pd.DataFrame({"close": close}, index=dates).to_csv(tmp_path / "NVDA.csv")
    pd.DataFrame({"close": close * 2}, index=dates).to_csv(tmp_path / "AMD.csv")
    rows = [holding(), holding("AMD"), holding("SMH", asset_class="ETF", underlyings=["NVDA", "AMD"])]
    context = portfolio_context(rows, str(tmp_path), "AMD", "Technology")
    assert context["candidate_held"]
    assert context["candidate_sector_exposure"]["level"] == "High"
    assert context["candidate_etf_overlap"] == ["SMH"]
    assert len(context["etf_overlaps"]) == 2
    assert context["correlations"][0]["correlation"] == pytest.approx(1)
    assert context["price_data_unavailable"] == ["SMH"]
