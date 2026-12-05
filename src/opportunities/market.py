"""Market and sector ETF proxies; not market-wide breadth."""

import pandas as pd

from src.opportunities.scoring import _validate_prices, _return_20

SECTOR_ETFS = {
    "Technology": ("XLK",),
    "Healthcare": ("XLV",),
    "Financials": ("XLF",),
    "Industrials": ("XLI",),
    "Energy": ("XLE",),
    "Consumer": ("XLY", "XLP"),
    "Utilities": ("XLU",),
    "Real Estate": ("XLRE",),
    "Communication Services": ("XLC",),
    "Materials": ("XLB",),
}


def market_intelligence(market: dict, prices: dict[str, pd.DataFrame]) -> dict:
    as_of = market["as_of"]

    def valid(symbol: str, minimum: int) -> pd.DataFrame:
        frame = prices.get(symbol)
        if frame is None or frame.empty:
            raise ValueError(f"{symbol} data unavailable.")
        frame = _validate_prices(frame.sort_index(), ("close",), minimum)
        if frame.index[-1].date().isoformat() != as_of:
            raise ValueError(f"{symbol} price date differs from the market snapshot.")
        return frame

    def index_status(close: float, ema: float) -> dict:
        return {
            "above_ema50": close > ema,
            "status": "Bullish" if close > ema else "Bearish" if close < ema else "Neutral",
        }

    indexes = {"SPY": index_status(market["spy_close"], market["spy_ema50"])}
    for symbol in ("QQQ", "IWM"):
        try:
            frame = valid(symbol, 50)
            ema = float(frame["close"].ewm(span=50, adjust=False, min_periods=50).mean().iloc[-1])
            indexes[symbol] = index_status(float(frame["close"].iloc[-1]), ema)
        except ValueError as exc:
            indexes[symbol] = {"error": str(exc)}
    checks = [indexes[symbol].get("above_ema50") for symbol in ("SPY", "QQQ", "IWM")]
    health = None if any(value is None for value in checks) else 25 * (sum(checks) + (market["vix"] < 20))
    sectors = []
    for sector, symbols in SECTOR_ETFS.items():
        try:
            excess = sum(_return_20(valid(symbol, 21)) for symbol in symbols) / len(symbols) - market["spy_return_20d"]
            score = max(0.0, min(100.0, 50 + 500 * excess))
            sectors.append({
                "sector": sector, "symbols": list(symbols), "excess_return": excess, "score": score,
                "leadership": "Leading" if score >= 65 else "Lagging" if score <= 35 else "Neutral",
            })
        except ValueError as exc:
            sectors.append({"sector": sector, "symbols": list(symbols), "error": str(exc), "score": None})
    sectors.sort(key=lambda row: (row["score"] is None, -(row["score"] or 0), row["sector"]))
    return {
        "as_of": as_of, "regime": market["regime"], "vix": market["vix"], "indexes": indexes,
        "health_score": health, "breadth": None, "advance_decline": None, "sectors": sectors,
    }
