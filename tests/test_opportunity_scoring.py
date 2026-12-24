import numpy as np
import pandas as pd
import pytest

from src.opportunities.scoring import market_regime, technical_factors, trade_score


@pytest.fixture
def prices():
    index = pd.date_range("2025-01-01", periods=300, freq="B")
    close = np.linspace(100, 160, len(index))
    return pd.DataFrame({
        "open": close * 0.995, "high": close * 1.01, "low": close * 0.99,
        "close": close, "volume": np.full(len(index), 1000.0),
    }, index=index)


def test_market_rules_and_synchronized_dates(prices):
    qqq = prices.copy()
    qqq.loc[qqq.index[-20:], "close"] *= 1.05
    vix = prices[["close"]].copy()
    vix["close"] = 15.0
    market = market_regime(prices, qqq, vix)
    assert market["regime"] == "BULL"
    assert market["rule_agreement"] == 1
    assert all(market["rules"].values())
    synchronized = market_regime(prices, qqq.iloc[:-1], vix)
    assert synchronized["as_of"] == qqq.iloc[:-1].index[-1].date().isoformat()
    disjoint_vix = vix.copy()
    disjoint_vix.index = disjoint_vix.index + pd.offsets.BDay(400)
    with pytest.raises(ValueError, match="price dates do not match"):
        market_regime(prices, qqq, disjoint_vix)


def test_technical_factors_and_relative_returns(prices):
    vix = prices[["close"]].copy()
    vix["close"] = 15.0
    market = market_regime(prices, prices, vix)
    stock = prices.copy()
    stock.loc[stock.index[-20:], ["open", "high", "low", "close"]] *= 1.05
    factors = technical_factors(stock, market)
    assert factors["as_of"] == market["as_of"]
    assert factors["rs_spy"] == pytest.approx(factors["return_20d"] - market["spy_return_20d"])
    assert factors["relative_strength"] == "Outperformer"
    assert factors["trend_score"] == 80
    assert 0 <= factors["rsi14"] <= 100
    assert factors["atr14"] > 0
    assert factors["volume_ratio"] == pytest.approx(1)
    assert factors["distance_52w_high"] <= 0
    assert factors["support_20"] == pytest.approx(stock["low"].iloc[-20:].min())
    assert factors["resistance_20"] == pytest.approx(stock["high"].iloc[-20:].max())
    with pytest.raises(ValueError, match="price dates do not match"):
        technical_factors(stock.iloc[:-1], market)


def test_trade_score_weights_risk_penalty_and_thresholds():
    factors = {"trend_score": 100, "rs_spy": 0.1, "rs_qqq": 0.1, "volume_ratio": 2, "atr_fraction": 0.02}
    result = trade_score(factors, 1, 1)
    assert result["score"] == 100
    assert result["classification"] == "High Conviction"
    factors["atr_fraction"] = 0.06
    assert trade_score(factors, 1, 1)["score"] == pytest.approx(80)
    assert trade_score(factors, 1, 1)["classification"] == "High Conviction"
    factors["atr_fraction"] = 0.12
    assert trade_score(factors, 1, 1)["classification"] == "No Edge"
    with pytest.raises(ValueError, match="Sentiment score"):
        trade_score(factors, 0.5, float("nan"))


def test_missing_or_insufficient_factors_are_explicit(prices):
    with pytest.raises(ValueError, match="252"):
        technical_factors(prices.iloc[:251], {"as_of": prices.index[-1].date().isoformat()})
    vix = prices[["close"]].copy()
    vix["close"] = 15.0
    market = market_regime(prices, prices, vix)
    broken = prices.copy()
    broken.loc[broken.index[-2], "volume"] = np.nan
    with pytest.raises(ValueError, match="missing or non-finite"):
        technical_factors(broken, market)
