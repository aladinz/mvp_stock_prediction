"""Transparent, illustrative decision context for an opportunity snapshot."""

import math


def decision_context(candidate: dict) -> dict:
    factors = candidate["factors"]
    close, atr = factors["close"], factors["atr14"]
    if not all(math.isfinite(value) and value > 0 for value in (close, atr)):
        raise ValueError("A positive close and ATR are required for an illustrative setup.")
    entry_low, entry_high = close - 0.25 * atr, close + 0.25 * atr
    stop = close - 1.5 * atr
    setup = None
    if stop > 0 and entry_low > stop:
        setup = {
            "entry_low": entry_low, "entry_high": entry_high, "entry_midpoint": close,
            "stop": stop, "target_1": close + 1.5 * atr, "target_2": close + 3 * atr,
            "reward_risk_1": 1.0, "reward_risk_2": 2.0,
            "horizon": candidate["horizon"],
        }
    forecasts = candidate["forecast"]["forecasts"]
    by_horizon = {row["trading_days"]: row["prob_up"] for row in forecasts}
    expected = (1, 5, 10, 21)
    if any(day not in by_horizon or not math.isfinite(by_horizon[day]) or not 0 <= by_horizon[day] <= 1 for day in expected):
        raise ValueError("All four valid horizon scores are required.")
    directions = [by_horizon[day] >= 0.5 for day in expected]
    if all(directions):
        agreement = "Bullish across all horizons"
    elif not any(directions):
        agreement = "Bearish across all horizons"
    elif not any(directions[:2]) and all(directions[2:]):
        agreement = "Short-term weakness, longer-term strength"
    elif all(directions[:2]) and not any(directions[2:]):
        agreement = "Short-term strength, longer-term weakness"
    else:
        agreement = "Mixed across horizons"
    score = candidate["trade_score"]
    explanation = None
    if score:
        weights = {"trend": 0.40, "relative_strength": 0.25, "model": 0.20, "volume": 0.10, "sentiment": 0.05}
        contributions = {name: score["components"][name] * weight for name, weight in weights.items()}
        explanation = {
            "contributions": contributions,
            "before_risk": score["before_risk"],
            "risk_multiplier": score["risk_multiplier"],
            "risk_adjustment": score["score"] - score["before_risk"],
            "score": score["score"],
        }
    return {
        "setup": setup,
        "horizon_agreement": agreement,
        "outlooks": [{"trading_days": day, "prob_up": by_horizon[day],
                      "score_distance": abs(by_horizon[day] - 0.5) * 2} for day in expected],
        "explanation": explanation,
    }


def coach_insight(candidate: dict, rows: list[dict], minimum: int = 20) -> dict:
    """Compare previously completed snapshots, not trades or independent trials."""
    score = candidate["trade_score"]
    if not score:
        return {"samples": 0, "available": False}
    peers = [
        row for row in rows
        if row["net_return"] is not None and row["horizon"] == candidate["horizon"]
        and row["classification"] == score["classification"]
        and row["recorded_at"] < candidate["recorded_at"]
    ]
    matches = [row for row in peers if row["regime"] == candidate["market"]["regime"]]
    regimes = []
    for regime in sorted({row["regime"] for row in peers}):
        values = [row["net_return"] for row in peers if row["regime"] == regime]
        if len(values) >= minimum:
            regimes.append({"regime": regime, "samples": len(values), "average_return": sum(values) / len(values)})
    regimes.sort(key=lambda row: row["average_return"])
    result = {"samples": len(matches), "available": len(matches) >= minimum,
              "best_regime": regimes[-1] if len(regimes) >= 2 else None,
              "worst_regime": regimes[0] if len(regimes) >= 2 else None}
    if result["available"]:
        returns = [row["net_return"] for row in matches]
        gains = [value for value in returns if value > 0]
        losses = [value for value in returns if value < 0]
        result.update(
            win_rate=len(gains) / len(returns),
            average_gain=sum(gains) / len(gains) if gains else None,
            average_loss=sum(losses) / len(losses) if losses else None,
        )
    return result
