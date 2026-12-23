import numpy as np
import pandas as pd
import pytest

from src.opportunities import breadth
from src.opportunities.breadth import calculate_breadth, parse_holdings
from src.opportunities.decision import suggest_chart_pattern


def holdings(date="Dec 03, 2026"):
    rows = [f'Fund Holdings as of,"{date}"', "Ticker,Name,Type,Exchange", '"BRK B","Example","EQUITY","NYSE"']
    rows += [f'"T{i}","Example","EQUITY","NYSE"' for i in range(499)]
    rows += ['"CASH","Cash","CASH","-"']
    return "\n".join(rows)


def test_holdings_parse_and_freshness():
    day, tickers, excluded = parse_holdings(holdings(), "2026-12-04")
    assert day == "2026-12-03"
    assert tickers[0] == "BRK-B" and len(tickers) == 500
    assert excluded == []
    with pytest.raises(ValueError, match="not current"):
        parse_holdings(holdings("Nov 01, 2026"), "2026-12-04")
    with pytest.raises(ValueError, match="not current"):
        parse_holdings(holdings("Dec 05, 2026"), "2026-12-04")
    with pytest.raises(ValueError, match="incomplete"):
        parse_holdings('Fund Holdings as of,"Dec 03, 2026"\nTicker,Type,Exchange\nA,EQUITY,NYSE', "2026-12-04")
    with pytest.raises(ValueError, match="exchanges unavailable"):
        parse_holdings('Fund Holdings as of,"Dec 03, 2026"\nTicker,Type\nA,EQUITY', "2026-12-04")


def test_unlisted_holdings_are_excluded_from_download_and_reported(monkeypatch):
    import io

    content = holdings() + '\n"HOLX","Hologic","EQUITY","NO MARKET (E.G. UNLISTED)"'
    monkeypatch.setattr(breadth, "_cache", None)
    monkeypatch.setattr(breadth, "urlopen", lambda *args, **kwargs: io.BytesIO(content.encode()))
    downloaded = []

    def download(tickers, **kwargs):
        downloaded.extend(tickers)
        return breadth_batch(tickers, len(tickers))

    monkeypatch.setattr(breadth.yf, "download", download)
    result = breadth.load_breadth({"snapshot_id": "test", "as_of": "2026-12-04"})
    assert "HOLX" not in downloaded
    assert result["excluded_unlisted"] == ["HOLX"]
    assert result["total"] == 500
    assert result["covered"] == 500
    assert result["usable"]


def breadth_batch(symbols, up_count, missing=()):
    index = pd.bdate_range(end="2026-12-04", periods=50)
    data = {("SPY", "Close"): np.linspace(100, 110, 50)}
    for i, symbol in enumerate(symbols):
        data[(symbol, "Close")] = np.linspace(100, 110 if i < up_count else 90, 50)
        if symbol in missing:
            data[(symbol, "Close")][-1] = np.nan
    return pd.DataFrame(data, index=index)


def test_breadth_coverage_and_market_threshold_uncertainty():
    symbols = [f"T{i}" for i in range(100)]
    result = calculate_breadth(symbols, [breadth_batch(symbols, 60, symbols[-4:])], "2026-12-04")
    assert result["usable"] and result["covered"] == 96
    assert result["above"] == 60 and result["percent"] == pytest.approx(62.5)
    uncertain = calculate_breadth(symbols, [breadth_batch(symbols, 49, symbols[-4:])], "2026-12-04")
    assert not uncertain["usable"] and "could change" in uncertain["reason"]
    insufficient = calculate_breadth(symbols, [breadth_batch(symbols, 60, symbols[-6:])], "2026-12-04")
    assert not insufficient["usable"]
    stale = calculate_breadth(symbols, [breadth_batch(symbols, 60)], "2026-12-05")
    assert not stale["usable"] and stale["covered"] == 0


def test_pattern_hints_are_narrow_and_optional():
    prices = pd.DataFrame({"close": [100.0] * 21, "high": [102.0] * 21, "low": [98.0] * 21})
    assert suggest_chart_pattern(prices)["pattern"] == "Consolidation"
    prices.loc[20, "close"] = 103
    assert suggest_chart_pattern(prices)["pattern"] == "Breakout"
    prices.loc[20, "close"] = 100
    prices.loc[0:19, "high"] = 120
    assert suggest_chart_pattern(prices)["pattern"] is None
