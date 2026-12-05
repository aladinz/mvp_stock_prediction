import numpy as np
import pandas as pd

from src.opportunities.market import SECTOR_ETFS, market_intelligence


def test_market_health_and_sector_proxies_do_not_claim_breadth():
    dates = pd.date_range("2026-01-01", periods=100, freq="B")
    frame = pd.DataFrame({"close": np.linspace(100, 130, 100)}, index=dates)
    market = {"as_of": dates[-1].date().isoformat(), "regime": "BULL", "vix": 19,
              "spy_close": 120, "spy_ema50": 110, "spy_return_20d": 0.01}
    symbols = {"QQQ", "IWM", *(symbol for group in SECTOR_ETFS.values() for symbol in group)}
    prices = {symbol: frame for symbol in symbols}
    result = market_intelligence(market, prices)
    assert result["health_score"] == 100
    assert result["breadth"] is None and result["advance_decline"] is None
    assert len(result["sectors"]) == 10
    assert all(row["score"] is not None for row in result["sectors"])
    assert result["indexes"]["SPY"]["status"] == "Bullish"
    market["spy_close"] = market["spy_ema50"]
    assert market_intelligence(market, prices)["indexes"]["SPY"]["status"] == "Neutral"
    market["spy_close"] = 100
    assert market_intelligence(market, prices)["indexes"]["SPY"]["status"] == "Bearish"
    del prices["IWM"]
    del prices["XLP"]
    result = market_intelligence(market, prices)
    assert result["health_score"] is None
    assert next(row for row in result["sectors"] if row["sector"] == "Consumer")["score"] is None
