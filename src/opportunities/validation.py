"""Rule-based trade validation using synchronized prices and explicit trader inputs."""

import math
from decimal import Decimal

import pandas as pd

from src.opportunities.scoring import _validate_prices

SECTOR_PROXIES = {
    "XLK": "Technology", "XLV": "Healthcare", "XLF": "Financials",
    "XLI": "Industrials", "XLE": "Energy", "XLY": "Consumer Discretionary",
    "XLP": "Consumer Staples", "XLU": "Utilities", "XLRE": "Real Estate",
    "XLC": "Communication Services", "XLB": "Materials", "SMH": "Semiconductors (industry)",
}
PATTERNS = {
    "High Tight Flag": (15, "PASS"), "Cup and Handle": (15, "PASS"),
    "Bull Flag": (14, "PASS"), "Ascending Triangle": (14, "PASS"),
    "Flat Base": (13, "PASS"), "Pullback to Support": (13, "PASS"),
    "Breakout": (11, "PASS"), "Trend Continuation": (11, "PASS"),
    "Consolidation": (8, "WARN"), "Unconfirmed or messy base": (6, "WARN"),
}
WEIGHTS = (20, 15, 15, 15, 10, 15, 10, 10, 15, 10)


def _number(inputs: dict, key: str, *, minimum: float = 0, maximum: float | None = None,
            inclusive_minimum: bool = True) -> float | None:
    value = inputs.get(key)
    if value is None:
        return None
    try:
        finite = isinstance(value, (int, float)) and math.isfinite(value)
    except OverflowError:
        finite = False
    if (isinstance(value, bool) or not finite or value < minimum
            or (not inclusive_minimum and value == minimum)
            or (maximum is not None and value > maximum)):
        raise ValueError(f"Invalid {key}.")
    return float(value)


def _choice(inputs: dict, key: str, options: tuple) -> object:
    value = inputs.get(key)
    if value is not None and (type(value) not in (str, bool) or value not in options):
        raise ValueError(f"Invalid {key}.")
    return value


def _frame(prices: dict, symbol: str, as_of: str, columns: tuple[str, ...], minimum: int) -> pd.DataFrame:
    frame = prices.get(symbol)
    if frame is None or frame.empty:
        raise ValueError(f"{symbol} price history unavailable.")
    frame = _validate_prices(frame.sort_index(), columns, minimum)
    if frame.index[-1].date().isoformat() != as_of:
        raise ValueError(f"{symbol} price date differs from the market snapshot.")
    frame = frame.iloc[-minimum:]
    if "high" in columns and "low" in columns and (
        (frame["high"] < frame["low"]).any() or (frame["close"] > frame["high"]).any()
        or (frame["close"] < frame["low"]).any()
    ):
        raise ValueError(f"{symbol} price history contains inconsistent high, low or close.")
    return frame


def _return(frame: pd.DataFrame, sessions: int) -> float:
    return float(frame["close"].iloc[-1] / frame["close"].iloc[-sessions - 1] - 1)


def validate_trade(ticker: str, market: dict, prices: dict, inputs: dict) -> dict:
    """Evaluate the agreed checklist; unknown inputs never become passing scores."""
    if not isinstance(inputs, dict):
        raise ValueError("Validation inputs must be an object.")
    side = _choice(inputs, "side", ("LONG", "SHORT"))
    proxy = _choice(inputs, "sector_proxy", tuple(SECTOR_PROXIES))
    pattern = _choice(inputs, "pattern", tuple(PATTERNS))
    catalyst = _choice(inputs, "catalyst_confirmed", (True, False))
    structure = _choice(inputs, "structure_confirmed", (True, False))
    earnings_state = _choice(inputs, "earnings_state", ("days", "none"))
    breadth = _number(inputs, "breadth_percent", maximum=100)
    vix_limit = _number(inputs, "vix_threshold", inclusive_minimum=False)
    entry = _number(inputs, "entry", inclusive_minimum=False)
    stop = _number(inputs, "stop", inclusive_minimum=False)
    target = _number(inputs, "target", inclusive_minimum=False)
    exit_price = _number(inputs, "exit", inclusive_minimum=False)
    shares = _number(inputs, "shares", inclusive_minimum=False)
    equity = _number(inputs, "account_equity", inclusive_minimum=False)
    days = _number(inputs, "earnings_days")
    if days is not None and not days.is_integer():
        raise ValueError("Earnings days must be a whole number.")
    if earnings_state == "none" and days is not None:
        raise ValueError("Choose earnings days or verified no upcoming earnings, not both.")

    as_of = market["as_of"]
    filters = []

    def add(name: str, index: int, status: str, points: int | None, reason: str) -> None:
        filters.append({"name": name, "status": status, "points": points,
                        "maximum": WEIGHTS[index], "reason": reason})

    def get(symbol: str, columns: tuple[str, ...], minimum: int) -> tuple[pd.DataFrame | None, str | None]:
        try:
            return _frame(prices, symbol, as_of, columns, minimum), None
        except ValueError as exc:
            return None, str(exc)

    spy, spy_error = get("SPY", ("close",), 127)
    qqq, qqq_error = get("QQQ", ("close",), 50)
    stock_rs, rs_error = get(ticker, ("close",), 127)
    stock_trend, trend_error = get(ticker, ("close",), 201)
    stock_volume, volume_error = get(ticker, ("close", "volume"), 21)
    stock_atr, atr_error = get(ticker, ("close", "high", "low"), 201)
    if spy is not None and qqq is not None and not spy.index[-50:].equals(qqq.index):
        qqq_error = "SPY and QQQ do not share the same last 50 trading sessions."
    if not spy_error and not qqq_error and breadth is not None and vix_limit is not None:
        checks = [spy["close"].iloc[-1] > spy["close"].iloc[-50:].mean(),
                  qqq["close"].iloc[-1] > qqq["close"].iloc[-50:].mean(),
                  market["vix"] < vix_limit, breadth > 50]
        count = sum(checks)
        status, points = ("PASS", 20) if count == 4 else ("WARN", 10) if count >= 2 else ("FAIL", 0)
        def yes_no(value: bool) -> str:
            return "yes" if value else "no"
        add("Market environment", 0, status, points,
            f"{count}/4 checks: SPY above 50 SMA: {yes_no(checks[0])}; QQQ above 50 SMA: {yes_no(checks[1])}; "
            f"VIX {market['vix']:.2f} below {vix_limit:g}: {yes_no(checks[2])}; breadth {breadth:g}% above 50%: {yes_no(checks[3])}.")
    else:
        add("Market environment", 0, "UNAVAILABLE", None,
            "; ".join(filter(None, (spy_error, qqq_error, "Breadth required." if breadth is None else None,
                                    "VIX threshold required." if vix_limit is None else None))))

    if stock_rs is not None and spy is not None and not stock_rs.index.equals(spy.index):
        rs_error = "Ticker and SPY do not share the same last 127 trading sessions."
    if stock_rs is not None and spy is not None and not rs_error:
        differences = [_return(stock_rs, period) - _return(spy, period) for period in (21, 63, 126)]
        leading = sum(value > limit for value, limit in zip(differences, (0.01, 0.02, 0.03)))
        lagging = sum(value < limit for value, limit in zip(differences, (-0.02, -0.04, -0.05)))
        status, points = ("PASS", 15) if leading >= 2 else ("FAIL", 0) if lagging >= 2 else ("WARN", 10)
        add("Relative strength", 1, status, points, "Excess vs SPY (21/63/126 sessions): " +
            " / ".join(f"{value * 100:+.2f}%" for value in differences) + ".")
    else:
        add("Relative strength", 1, "UNAVAILABLE", None, "; ".join(filter(None, (rs_error, spy_error))))

    sector_frames = {}
    sector_errors = []
    for symbol in SECTOR_PROXIES:
        frame, error = get(symbol, ("close",), 50)
        if error:
            sector_errors.append(error)
        else:
            sector_frames[symbol] = frame
    if not sector_errors:
        reference = sector_frames["XLK"].index[-22:]
        for symbol, frame in sector_frames.items():
            if not frame.index[-22:].equals(reference):
                sector_errors.append(f"{symbol} does not share the proxy universe's last 22 trading sessions.")
    if proxy is None or sector_errors:
        add("Sector strength", 2, "UNAVAILABLE", None,
            "; ".join((["Select a sector proxy."] if proxy is None else []) + sector_errors))
    else:
        returns = {symbol: _return(frame, 21) for symbol, frame in sector_frames.items()}
        rank = 1 + sum(value > returns[proxy] for value in returns.values())
        frame = sector_frames[proxy]
        above = frame["close"].iloc[-1] > frame["close"].iloc[-50:].mean()
        status, points = ("FAIL", 4) if not above or rank >= 9 else (
            ("PASS", 15) if rank <= 3 else ("WARN", 10))
        add("Sector strength", 2, status, points,
            f"{proxy} ({SECTOR_PROXIES[proxy]}) rank {rank}/12; 21-session return {returns[proxy] * 100:+.2f}%; above 50 SMA: {'yes' if above else 'no'}.")

    if stock_trend is None or side is None:
        add("Trend structure", 3, "UNAVAILABLE", None, trend_error or "Trade side required.")
    else:
        close = stock_trend["close"]
        ema20 = close.ewm(span=20, adjust=False, min_periods=20).mean().iloc[-1]
        sma50, sma200 = close.rolling(50).mean(), close.rolling(200).mean()
        sign = 1 if side == "LONG" else -1
        checks = [sign * (close.iloc[-1] - value) > 0 for value in (ema20, sma50.iloc[-1], sma200.iloc[-1])]
        checks += [sign * (average.iloc[-1] - average.iloc[-2]) > 0 for average in (sma50, sma200)]
        count = sum(checks)
        status, points = ("PASS", 15) if count >= 4 and checks[1] and checks[2] else (
            ("WARN", 9) if count >= 3 else ("FAIL", 2))
        names = ("20 EMA", "50 SMA", "200 SMA", "50 SMA slope", "200 SMA slope")
        details = "; ".join(f"{name}: {'yes' if passed else 'no'}" for name, passed in zip(names, checks))
        add("Trend structure", 3, status, points,
            f"{side}: {count}/5 aligned; {details}.")

    atr = None
    if stock_volume is None:
        add("Volume confirmation", 4, "UNAVAILABLE", None, volume_error)
    else:
        volume, close = stock_volume["volume"], stock_volume["close"]
        rvol = float(volume.iloc[-1] / volume.iloc[-21:-1].mean())
        changed, expanded = close.diff().iloc[-20:], volume.diff().iloc[-20:] > 0
        accumulation = int(((changed > 0) & expanded).sum())
        distribution = int(((changed < 0) & expanded).sum())
        status, points = ("PASS", 10) if rvol >= 1.2 and accumulation >= distribution else (
            ("FAIL", 0) if rvol < 0.85 or distribution > accumulation else ("WARN", 5))
        add("Volume confirmation", 4, status, points,
            f"RVOL {rvol:.2f}x; accumulation {accumulation}, distribution {distribution} over 20 sessions.")
    if stock_atr is not None:
        close = stock_atr["close"]
        true_range = pd.concat([stock_atr["high"] - stock_atr["low"],
                                (stock_atr["high"] - close.shift(1)).abs(),
                                (stock_atr["low"] - close.shift(1)).abs()], axis=1).max(axis=1)
        atr = float(true_range.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[-1])

    if pattern is None:
        add("Technical setup quality", 5, "UNAVAILABLE", None, "Select a trader-verified chart pattern.")
    else:
        points, status = PATTERNS[pattern]
        add("Technical setup quality", 5, status, points, f"Trader-selected pattern: {pattern}.")

    if catalyst is False or (earnings_state == "days" and days is not None and days <= 7):
        add("Catalyst risk", 6, "FAIL", 0, "Unverified catalyst or earnings within 7 calendar days.")
    elif catalyst is None or earnings_state is None or (earnings_state == "days" and days is None):
        add("Catalyst risk", 6, "UNAVAILABLE", None, "Confirm catalysts and earnings timing.")
    elif earnings_state == "days" and days <= 14:
        add("Catalyst risk", 6, "WARN", 5, f"Earnings in {int(days)} calendar days; catalysts verified.")
    else:
        add("Catalyst risk", 6, "PASS", 10,
            "Catalysts verified; " + (f"earnings in {int(days)} calendar days." if days is not None else "no upcoming earnings verified."))

    valid_stop = side is not None and entry is not None and stop is not None and (
        stop < entry if side == "LONG" else stop > entry)
    risk = abs(Decimal(str(entry)) - Decimal(str(stop))) if entry is not None and stop is not None else None
    if side is None or entry is None or stop is None:
        add("Stop placement", 7, "UNAVAILABLE", None, "Trade side, entry and stop are required.")
    elif not valid_stop:
        add("Stop placement", 7, "FAIL", 0, "Stop is on the wrong side of entry or equal to entry.")
    elif atr is None or atr <= 0 or structure is None:
        add("Stop placement", 7, "UNAVAILABLE", None, atr_error or "Positive ATR and structure confirmation are required.")
    else:
        multiple = risk / Decimal(str(atr))
        status, points = ("PASS", 10) if 1 <= multiple <= Decimal("2.5") and structure else (
            ("WARN", 6) if Decimal("0.75") <= multiple <= 3 else ("FAIL", 0))
        add("Stop placement", 7, status, points, f"Risk/share {risk:.2f}; ATR {atr:.2f}; cushion {multiple:.2f}x; structure confirmed: {'yes' if structure else 'no'}.")

    rr = None
    if side is None or entry is None or stop is None or target is None:
        add("Reward/risk or exit R", 8, "UNAVAILABLE", None, "Side, entry, stop and proposed target are required.")
    elif not valid_stop:
        add("Reward/risk or exit R", 8, "FAIL", 0, "Invalid stop prevents reward/risk calculation.")
    elif (target <= entry if side == "LONG" else target >= entry):
        add("Reward/risk or exit R", 8, "FAIL", 0, "Target is not on the profitable side of entry.")
        rr = 0.0
    else:
        rr = abs(Decimal(str(target)) - Decimal(str(entry))) / risk
        if exit_price is not None:
            exit_r = (Decimal(str(exit_price)) - Decimal(str(entry))) / risk * (1 if side == "LONG" else -1)
            status, points = ("PASS", 15) if exit_r >= 2 else ("PASS", 10) if exit_r >= 1 else (
                ("WARN", 6) if exit_r >= 0 else ("FAIL", 0))
            reason = f"Realized exit R {exit_r:.2f}; proposed target R:R {rr:.2f}:1."
        else:
            status, points = ("PASS", 15) if rr >= 2 else ("WARN", 8) if rr >= Decimal("1.5") else ("FAIL", 0)
            reason = f"Proposed target R:R {rr:.2f}:1."
        add("Reward/risk or exit R", 8, status, points, reason)

    if shares is None or equity is None or entry is None or stop is None:
        add("Position sizing", 9, "UNAVAILABLE", None, "Shares, account equity, entry and stop are required.")
    else:
        allocation = Decimal(str(shares)) * Decimal(str(entry)) / Decimal(str(equity)) * 100
        risk_percent = Decimal(str(shares)) * risk / Decimal(str(equity)) * 100
        status, points = ("PASS", 10) if risk_percent <= 2 and allocation <= 25 else (
            ("WARN", 5) if risk_percent <= 3 and allocation <= 40 else ("FAIL", 0))
        add("Position sizing", 9, status, points, f"Allocation {allocation:.2f}%; distance-based account risk {risk_percent:.2f}%.")

    missing_earnings = earnings_state is None or (earnings_state == "days" and days is None)
    missing_inputs = (["Earnings timing"] if missing_earnings else []) + (
        ["Catalyst confirmation"] if catalyst is None else []) + (
        ["Stop structure confirmation"] if structure is None else [])
    complete = all(item["points"] is not None for item in filters) and not missing_inputs
    result = {"ticker": ticker, "as_of": as_of, "filters": filters,
              "completed_filters": sum(item["points"] is not None for item in filters),
              "total_filters": 10, "raw_score": None, "overall_score": None,
              "grade": None, "confluence_score": None, "recommendation": None,
              "missing_inputs": missing_inputs,
              "hard_blockers": (["Earnings within 7 calendar days"] if earnings_state == "days" and days is not None and days <= 7 else [])
              + (["Invalid stop"] if side is not None and entry is not None and stop is not None and not valid_stop else []),
              "strengths": [item["name"] for item in sorted(filters, key=lambda item: -(item["points"] or 0) / item["maximum"])
                            if item["status"] == "PASS"][:3],
              "risks": [item["name"] for status in ("FAIL", "UNAVAILABLE", "WARN")
                        for item in filters if item["status"] == status][:3]}
    if not complete:
        return result
    scores = [item["points"] for item in filters]
    total = sum(scores)
    overall = math.floor(total / 135 * 100 + 0.5)
    grade = "A+" if overall >= 95 else "A" if overall >= 90 else "B" if overall >= 80 else (
        "C" if overall >= 70 else "D" if overall >= 60 else "F")
    market_status = filters[0]["status"]
    if market_status == "FAIL" and grade in ("A+", "A"):
        grade = "B"
    confluence = math.floor((sum(scores[index] for index in (0, 1, 2, 3, 4, 5, 7))
                             + scores[8] / 15 * 10) * 100 / 110 + 0.5)
    confluence = max(0, min(100, confluence - (20 if market_status == "FAIL" else 8 if market_status == "WARN" else 0)))
    blocked = filters[6]["status"] == "FAIL" or not valid_stop
    if overall < 65 or blocked or market_status == "FAIL" or rr < Decimal("1.5"):
        recommendation = "REJECT TRADE"
    elif overall >= 80 and market_status == "PASS" and filters[6]["status"] == "PASS" and rr >= 2:
        recommendation = "LOG OPEN TRADE"
    else:
        recommendation = "SAVE PENDING"
    result.update(raw_score=total, overall_score=overall, grade=grade,
                  confluence_score=confluence, recommendation=recommendation)
    return result
