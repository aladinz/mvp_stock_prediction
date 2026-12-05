import numpy as np
import pandas as pd
import pytest

from src.opportunities.validation import PATTERNS, SECTOR_PROXIES, validate_trade


@pytest.fixture
def scenario():
    index = pd.bdate_range("2025-01-01", periods=260)

    def frame(growth):
        close = np.linspace(100, 100 + growth, len(index))
        volume = np.full(len(index), 100.0)
        volume[-1] = 150
        return pd.DataFrame({"close": close, "high": close + 2, "low": close - 2,
                             "volume": volume}, index=index)

    prices = {"TEST": frame(120), "SPY": frame(20), "QQQ": frame(25)}
    prices.update({symbol: frame(60 - i * 2) for i, symbol in enumerate(SECTOR_PROXIES)})
    market = {"as_of": index[-1].date().isoformat(), "vix": 15}
    inputs = {"side": "LONG", "sector_proxy": "XLK", "pattern": "High Tight Flag",
              "catalyst_confirmed": True, "structure_confirmed": True,
              "earnings_state": "days", "earnings_days": 20,
              "breadth_percent": 60, "vix_threshold": 20,
              "entry": 100, "stop": 96, "target": 108, "exit": None,
              "shares": 10, "account_equity": 10000}
    return prices, market, inputs


def run(scenario):
    prices, market, inputs = scenario
    result = validate_trade("TEST", market, prices, inputs)
    return result, {item["name"]: item for item in result["filters"]}


def test_complete_calculation_and_confluence(scenario):
    result, checks = run(scenario)
    raw = sum(item["points"] for item in checks.values())
    confluence = sum(checks[name]["points"] for name in (
        "Market environment", "Sector strength", "Relative strength", "Trend structure",
        "Volume confirmation", "Technical setup quality", "Stop placement"))
    confluence += checks["Reward/risk or exit R"]["points"] / 15 * 10
    assert result["raw_score"] == raw
    assert result["overall_score"] == int(raw / 135 * 100 + 0.5)
    assert result["confluence_score"] == int(confluence / 110 * 100 + 0.5)
    assert result["recommendation"] == "LOG OPEN TRADE"
    assert result["grade"] in ("A+", "A", "B")


@pytest.mark.parametrize("breadth,vix,status,penalty", [(51, 19, "PASS", 0), (50, 20, "WARN", 8)])
def test_market_checks_and_confluence_penalty(scenario, breadth, vix, status, penalty):
    scenario[1]["vix"] = vix
    scenario[2]["breadth_percent"] = breadth
    result, checks = run(scenario)
    assert checks["Market environment"]["status"] == status
    values = [checks[name]["points"] for name in (
        "Market environment", "Sector strength", "Relative strength", "Trend structure",
        "Volume confirmation", "Technical setup quality", "Stop placement")]
    expected = int((sum(values) + checks["Reward/risk or exit R"]["points"] / 15 * 10) * 100 / 110 + 0.5) - penalty
    assert result["confluence_score"] == max(0, expected)


def test_market_failure_caps_grade_and_rejects(scenario):
    prices, market, inputs = scenario
    prices["SPY"]["close"] = np.linspace(200, 100, len(prices["SPY"]))
    prices["QQQ"]["close"] = np.linspace(200, 100, len(prices["QQQ"]))
    inputs["breadth_percent"] = 20
    result, checks = run(scenario)
    assert checks["Market environment"]["status"] == "FAIL"
    assert result["grade"] not in ("A", "A+")
    assert result["recommendation"] == "REJECT TRADE"


@pytest.mark.parametrize("pattern,expected", list(PATTERNS.items()))
def test_pattern_scores(scenario, pattern, expected):
    scenario[2]["pattern"] = pattern
    _, checks = run(scenario)
    assert (checks["Technical setup quality"]["points"], checks["Technical setup quality"]["status"]) == expected


@pytest.mark.parametrize("days,status,points", [(0, "FAIL", 0), (7, "FAIL", 0), (8, "WARN", 5),
                                                (14, "WARN", 5), (15, "PASS", 10)])
def test_earnings_boundaries(scenario, days, status, points):
    scenario[2]["earnings_days"] = days
    result, checks = run(scenario)
    assert (checks["Catalyst risk"]["status"], checks["Catalyst risk"]["points"]) == (status, points)
    if days <= 7:
        assert result["recommendation"] == "REJECT TRADE"
        assert result["hard_blockers"]


def test_unknown_and_verified_no_earnings_are_distinct(scenario):
    inputs = scenario[2]
    inputs.update(earnings_state=None, earnings_days=None)
    result, checks = run(scenario)
    assert checks["Catalyst risk"]["status"] == "UNAVAILABLE"
    assert result["recommendation"] is None and result["grade"] is None
    inputs["earnings_state"] = "none"
    assert run(scenario)[1]["Catalyst risk"]["status"] == "PASS"
    inputs["catalyst_confirmed"] = False
    assert run(scenario)[0]["recommendation"] == "REJECT TRADE"
    inputs["earnings_state"] = None
    result, checks = run(scenario)
    assert checks["Catalyst risk"]["status"] == "FAIL"
    assert result["recommendation"] is None


@pytest.mark.parametrize("stop,status,points", [(97, "WARN", 6), (96, "PASS", 10),
                                                (90, "PASS", 10), (88, "WARN", 6),
                                                (87, "FAIL", 0), (100, "FAIL", 0)])
def test_stop_boundaries(scenario, stop, status, points):
    scenario[2]["stop"] = stop
    _, checks = run(scenario)
    assert (checks["Stop placement"]["status"], checks["Stop placement"]["points"]) == (status, points)


@pytest.mark.parametrize("target,points", [(105.99, 0), (106, 8), (107.99, 8), (108, 15)])
def test_target_reward_risk_boundaries(scenario, target, points):
    scenario[2]["target"] = target
    result, checks = run(scenario)
    assert checks["Reward/risk or exit R"]["points"] == points
    if points == 0:
        assert result["recommendation"] == "REJECT TRADE"


@pytest.mark.parametrize("exit_price,points", [(99, 0), (100, 6), (104, 10), (108, 15)])
def test_realized_exit_uses_signed_r_and_still_requires_target(scenario, exit_price, points):
    scenario[2]["exit"] = exit_price
    result, checks = run(scenario)
    assert checks["Reward/risk or exit R"]["points"] == points
    scenario[2]["target"] = 94
    assert run(scenario)[0]["recommendation"] == "REJECT TRADE"
    scenario[2]["target"] = None
    assert run(scenario)[0]["recommendation"] is None


def test_short_side_and_invalid_stop(scenario):
    inputs = scenario[2]
    inputs.update(side="SHORT", stop=104, target=92, exit=96)
    result, checks = run(scenario)
    assert checks["Stop placement"]["status"] == "PASS"
    assert checks["Reward/risk or exit R"]["points"] == 10
    inputs["stop"] = 96
    result, checks = run(scenario)
    assert checks["Stop placement"]["status"] == "FAIL"
    assert result["recommendation"] == "REJECT TRADE"
    assert "Invalid stop" in result["hard_blockers"]


def test_decimal_price_reward_risk_boundary(scenario):
    scenario[2].update(entry=10.1, stop=10, target=10.25)
    _, checks = run(scenario)
    assert checks["Reward/risk or exit R"]["points"] == 8
    assert "1.50:1" in checks["Reward/risk or exit R"]["reason"]


@pytest.mark.parametrize("shares,equity,points", [(25, 10000, 10), (40, 10000, 5), (41, 10000, 0),
                                                 (50, 10000, 0)])
def test_position_sizing(scenario, shares, equity, points):
    scenario[2].update(shares=shares, account_equity=equity)
    assert run(scenario)[1]["Position sizing"]["points"] == points


def test_missing_and_stale_price_data_do_not_get_scores(scenario):
    scenario[0].pop("XLK")
    result, checks = run(scenario)
    assert checks["Sector strength"]["status"] == "UNAVAILABLE"
    assert result["overall_score"] is None and result["recommendation"] is None
    scenario[0]["TEST"] = scenario[0]["TEST"].iloc[:-1]
    _, checks = run(scenario)
    assert checks["Trend structure"]["status"] == "UNAVAILABLE"
    assert "date differs" in checks["Trend structure"]["reason"]


def test_incomplete_stock_history_scores_available_individual_filters(scenario):
    scenario[0]["TEST"] = scenario[0]["TEST"].iloc[-127:]
    result, checks = run(scenario)
    assert checks["Relative strength"]["points"] is not None
    assert checks["Volume confirmation"]["points"] is not None
    assert checks["Trend structure"]["status"] == "UNAVAILABLE"
    assert checks["Stop placement"]["status"] == "UNAVAILABLE"
    assert result["recommendation"] is None


def test_sector_below_sma_takes_precedence(scenario):
    frame = scenario[0]["XLK"]
    frame.loc[frame.index[-50:-22], "close"] = 220
    frame.loc[frame.index[-22:-1], "close"] = 100
    frame.loc[frame.index[-1], "close"] = 150
    _, checks = run(scenario)
    assert "rank 1/12" in checks["Sector strength"]["reason"]
    assert checks["Sector strength"]["status"] == "FAIL"
    assert checks["Sector strength"]["points"] == 4


@pytest.mark.parametrize("proxy,points", [("XLK", 15), ("XLI", 10), ("XLRE", 4)])
def test_sector_rank_thresholds(scenario, proxy, points):
    scenario[2]["sector_proxy"] = proxy
    assert run(scenario)[1]["Sector strength"]["points"] == points


@pytest.mark.parametrize("prior,points", [(90, 15), (100, 10), (110, 0)])
def test_relative_strength_thresholds(scenario, prior, points):
    stock, spy = scenario[0]["TEST"], scenario[0]["SPY"]
    spy.loc[:, "close"] = 100
    stock.loc[stock.index[-1], "close"] = 100
    for offset in (22, 64, 127):
        stock.loc[stock.index[-offset], "close"] = prior
    assert run(scenario)[1]["Relative strength"]["points"] == points


def test_volume_distribution_failure_precedes_warning(scenario):
    frame = scenario[0]["TEST"]
    frame.loc[frame.index[-1], "close"] = frame["close"].iloc[-2] - 1
    frame.loc[frame.index[-1], "volume"] = 105
    _, checks = run(scenario)
    assert checks["Volume confirmation"]["status"] == "FAIL"


def test_missing_structure_confirmation_does_not_grade_invalid_stop(scenario):
    scenario[2].update(stop=101, structure_confirmed=None)
    result, checks = run(scenario)
    assert checks["Stop placement"]["status"] == "FAIL"
    assert "Invalid stop" in result["hard_blockers"]
    assert result["recommendation"] is None


def test_service_fetches_only_public_symbols_and_does_not_save_inputs(scenario, monkeypatch, tmp_path):
    from src.opportunities import service

    prices, market, inputs = scenario
    requested = []

    class Fetcher:
        def __init__(self, path):
            assert path == str(tmp_path)

        def fetch_ticker(self, ticker, start, end):
            requested.append(ticker)
            return prices[ticker]

    monkeypatch.setattr(service, "DataFetcher", Fetcher)
    monkeypatch.setattr(service, "_market_for_id", lambda snapshot: market.copy())
    result = service.validate_candidate_trade("TEST", "snapshot", inputs, str(tmp_path))
    assert result["recommendation"] == "LOG OPEN TRADE"
    assert set(requested) == {"TEST", "SPY", "QQQ", *SECTOR_PROXIES}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("field,value", [("entry", 0), ("account_equity", -1), ("shares", float("inf")),
                                       ("breadth_percent", 101), ("earnings_days", 2.5), ("side", "HOLD"),
                                       ("structure_confirmed", 1)])
def test_invalid_inputs_are_errors(scenario, field, value):
    scenario[2][field] = value
    with pytest.raises(ValueError):
        run(scenario)
