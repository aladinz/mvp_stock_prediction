"""Transparent, uncalibrated market and swing-opportunity scoring."""

import math

import numpy as np
import pandas as pd


def _validate_prices(prices: pd.DataFrame, columns: tuple[str, ...], minimum: int) -> pd.DataFrame:
    if not isinstance(prices.index, pd.DatetimeIndex):
        raise ValueError("Price history must use dated observations.")
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError("Price history dates must be unique and ordered.")
    missing = [column for column in columns if column not in prices]
    if missing:
        raise ValueError(f"Price history is missing columns: {', '.join(missing)}.")
    if len(prices) < minimum:
        raise ValueError(f"At least {minimum} price observations are required.")
    relevant = prices.loc[:, list(columns)].iloc[-minimum:]
    if not np.isfinite(relevant.to_numpy(dtype=float)).all():
        raise ValueError("Price history contains missing or non-finite values.")
    if any((relevant[column] <= 0).any() for column in columns):
        raise ValueError("Price and volume values must be positive.")
    return prices


def _return_20(prices: pd.DataFrame) -> float:
    return float(prices["close"].iloc[-1] / prices["close"].iloc[-21] - 1)


def market_regime(spy: pd.DataFrame, qqq: pd.DataFrame, vix: pd.DataFrame) -> dict:
    """Classify a synchronized benchmark snapshot using four fixed rules."""
    spy = _validate_prices(spy, ("close",), 200)
    qqq = _validate_prices(qqq, ("close",), 21)
    vix = _validate_prices(vix, ("close",), 1)
    common_dates = spy.index.intersection(qqq.index).intersection(vix.index)
    if len(common_dates) < 200:
        raise ValueError("SPY, QQQ and VIX price dates do not match.")
    spy = spy.loc[spy.index.isin(common_dates)]
    qqq = qqq.loc[qqq.index.isin(common_dates)]
    vix = vix.loc[vix.index.isin(common_dates)]
    as_of = common_dates[-1]
    spy_close = float(spy["close"].iloc[-1])
    ema50 = float(spy["close"].ewm(span=50, adjust=False, min_periods=50).mean().iloc[-1])
    ema200 = float(spy["close"].ewm(span=200, adjust=False, min_periods=200).mean().iloc[-1])
    spy_return, qqq_return = _return_20(spy), _return_20(qqq)
    vix_level = float(vix["close"].iloc[-1])
    rules = {
        "SPY above 50 EMA": spy_close > ema50,
        "SPY above 200 EMA": spy_close > ema200,
        "QQQ 20-day return above SPY": qqq_return > spy_return,
        "VIX below 20": vix_level < 20,
    }
    positive = sum(rules.values())
    return {
        "as_of": as_of.date().isoformat(),
        "regime": "BULL" if positive >= 3 else "BEAR" if positive <= 1 else "NEUTRAL",
        "rule_agreement": max(positive, 4 - positive) / 4,
        "rules": rules,
        "spy_return_20d": spy_return,
        "qqq_return_20d": qqq_return,
        "spy_close": spy_close,
        "spy_ema50": ema50,
        "spy_ema200": ema200,
        "vix": vix_level,
    }


def technical_factors(prices: pd.DataFrame, market: dict) -> dict:
    """Calculate price factors and relative returns as of the benchmark date."""
    prices = _validate_prices(prices, ("open", "high", "low", "close", "volume"), 252)
    if prices.index[-1].date().isoformat() != market["as_of"]:
        raise ValueError("Ticker and market benchmark price dates do not match.")
    close, high, low = prices["close"], prices["high"], prices["low"]
    latest = float(close.iloc[-1])
    emas = {
        f"ema{span}": float(close.ewm(span=span, adjust=False, min_periods=span).mean().iloc[-1])
        for span in (20, 50, 200)
    }
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = -delta.clip(upper=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    if gain.iloc[-1] == 0 and loss.iloc[-1] == 0:
        rsi = 50.0
    elif loss.iloc[-1] == 0:
        rsi = 100.0
    else:
        rsi = float(100 - 100 / (1 + gain.iloc[-1] / loss.iloc[-1]))
    true_range = pd.concat([
        high - low, (high - close.shift(1)).abs(), (low - close.shift(1)).abs(),
    ], axis=1).max(axis=1)
    atr = float(true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[-1])
    volume_ratio = float(prices["volume"].iloc[-1] / prices["volume"].iloc[-21:-1].mean())
    ticker_return = _return_20(prices)
    rs_spy = ticker_return - market["spy_return_20d"]
    rs_qqq = ticker_return - market["qqq_return_20d"]
    rs_mean = (rs_spy + rs_qqq) / 2
    strength = (
        "Strong Outperformer" if rs_mean >= 0.10 else
        "Outperformer" if rs_mean >= 0.02 else
        "Underperformer" if rs_mean <= -0.02 else "Neutral"
    )
    contributors = {
        "Above 20 EMA": latest > emas["ema20"],
        "Above 50 EMA": latest > emas["ema50"],
        "Above 200 EMA": latest > emas["ema200"],
        "Volume expansion": volume_ratio >= 1.2,
        "Positive relative strength vs SPY": rs_spy > 0,
    }
    return {
        "as_of": market["as_of"], "close": latest, **emas, "rsi14": rsi, "atr14": atr,
        "atr_fraction": atr / latest, "volume_ratio": volume_ratio,
        "support_20": float(low.iloc[-20:].min()),
        "resistance_20": float(high.iloc[-20:].max()),
        "distance_52w_high": float(latest / high.iloc[-252:].max() - 1),
        "gap": float(prices["open"].iloc[-1] / close.iloc[-2] - 1),
        "return_20d": ticker_return, "rs_spy": rs_spy, "rs_qqq": rs_qqq,
        "relative_strength": strength, "trend_score": 20 * sum(contributors.values()),
        "trend_contributors": contributors,
    }


def trade_score(factors: dict, model_score: float, sentiment_score: float) -> dict:
    """Apply fixed component weights and an explicit ATR volatility overlay."""
    if not math.isfinite(model_score) or not 0 <= model_score <= 1:
        raise ValueError("Model score must be between 0 and 1.")
    if not math.isfinite(sentiment_score) or not -1 <= sentiment_score <= 1:
        raise ValueError("Sentiment score must be between -1 and 1.")
    atr_fraction = factors["atr_fraction"]
    if not math.isfinite(atr_fraction) or atr_fraction < 0:
        raise ValueError("ATR fraction must be finite and nonnegative.")

    def bounded(value: float) -> float:
        return max(0.0, min(100.0, value))

    relative = bounded(50 + 500 * (factors["rs_spy"] + factors["rs_qqq"]) / 2)
    volume = bounded(50 * factors["volume_ratio"])
    sentiment = 50 * (sentiment_score + 1)
    base = (0.40 * factors["trend_score"] + 0.25 * relative + 0.20 * model_score * 100
            + 0.10 * volume + 0.05 * sentiment)
    multiplier = max(0.5, 1 - max(0.0, atr_fraction - 0.02) * 5)
    score = bounded(base * multiplier)
    return {
        "score": score,
        "classification": (
            "High Conviction" if score >= 80 else "Medium Conviction" if score >= 65
            else "Weak Edge" if score >= 55 else "No Edge"
        ),
        "components": {
            "trend": factors["trend_score"], "relative_strength": relative,
            "model": model_score * 100, "volume": volume, "sentiment": sentiment,
        },
        "before_risk": base, "risk_multiplier": multiplier,
    }
