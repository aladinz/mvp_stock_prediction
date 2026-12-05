import pytest

from src.opportunities.decision import coach_insight, decision_context


def candidate():
    return {
        "recorded_at": "2026-12-05T00:00:00+00:00",
        "horizon": 5, "market": {"regime": "BULL"},
        "factors": {"close": 100.0, "atr14": 4.0},
        "forecast": {"forecasts": [
            {"trading_days": day, "prob_up": value}
            for day, value in [(1, 0.4), (5, 0.45), (10, 0.7), (21, 0.8)]
        ]},
        "trade_score": {
            "score": 58.5, "classification": "Weak Edge", "before_risk": 65, "risk_multiplier": 0.9,
            "components": {"trend": 80, "relative_strength": 40, "model": 50, "volume": 80, "sentiment": 100},
        },
    }


def test_setup_and_explanation_are_reconciled():
    result = decision_context(candidate())
    setup = result["setup"]
    assert (setup["entry_low"], setup["entry_high"], setup["stop"], setup["target_1"], setup["target_2"]) == (99, 101, 94, 106, 112)
    assert result["horizon_agreement"] == "Short-term weakness, longer-term strength"
    assert result["agreement_count"] == 2
    explanation = result["explanation"]
    assert sum(explanation["contributions"].values()) == pytest.approx(explanation["before_risk"])
    assert explanation["before_risk"] + explanation["risk_adjustment"] == pytest.approx(explanation["score"])
    assert explanation["contributions"]["sentiment"] <= 5


def test_nonpositive_stop_is_unavailable():
    row = candidate()
    row["factors"]["atr14"] = 100
    assert decision_context(row)["setup"] is None


def test_flat_outlook_is_not_claimed_as_bullish():
    row = candidate()
    for forecast in row["forecast"]["forecasts"]:
        forecast["prob_up"] = 0.5
    result = decision_context(row)
    assert result["horizon_agreement"] == "Mixed outlook"
    assert result["agreement_count"] == 4


def test_coach_requires_twenty_matching_completed_prior_snapshots():
    row = candidate()
    match = {"recorded_at": "2026-12-01T00:00:00+00:00", "net_return": 0.05, "horizon": 5,
             "regime": "BULL", "classification": "Weak Edge"}
    rows = [match.copy() for _ in range(19)]
    rows += [{**match, "horizon": 10}, {**match, "recorded_at": row["recorded_at"]}]
    result = coach_insight(row, rows)
    assert result["samples"] == 19 and not result["available"]
    rows.append({**match, "net_return": -0.02})
    result = coach_insight(row, rows)
    assert result["samples"] == 20
    assert result["win_rate"] == pytest.approx(0.95)
    assert result["average_gain"] == pytest.approx(0.05)
    assert result["average_loss"] == pytest.approx(-0.02)
    rows.extend([{**match, "regime": "BEAR", "net_return": -0.10} for _ in range(20)])
    result = coach_insight(row, rows)
    assert result["best_regime"]["regime"] == "BULL"
    assert result["worst_regime"]["regime"] == "BEAR"
