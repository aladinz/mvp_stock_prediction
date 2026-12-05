"""Out-of-sample, next-open execution for interactive one-day models."""

import numpy as np
import pandas as pd

from stock_prediction_engine.config import (
    BACKTEST_RISK_FREE_RATE,
    BACKTEST_TRADING_DAYS_PER_YEAR,
    BACKTEST_TRANSACTION_COST,
)


def backtest_holdout(prices: pd.DataFrame, signals: pd.Series) -> dict:
    """Simulate long/cash positions from close signals at the following open."""
    cost = BACKTEST_TRANSACTION_COST
    if not 0 <= cost < 1:
        raise ValueError("Backtest transaction cost must be between 0 and 1.")
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError("Backtest price dates must be unique and ordered.")
    if signals.empty or signals.index.has_duplicates or not signals.isin([0, 1]).all():
        raise ValueError("Backtest requires unique, binary holdout signals.")

    dates = prices.index[:-2]
    dates = dates[(dates >= signals.index.min()) & (dates <= signals.index.max())]
    if dates.empty or not signals.index.isin(prices.index).all():
        raise ValueError("Not enough price history for next-open execution.")

    entry = prices["open"].shift(-1).loc[dates]
    exit_price = prices["open"].shift(-2).loc[dates]
    if not (np.isfinite(entry).all() and np.isfinite(exit_price).all()
            and (entry > 0).all() and (exit_price > 0).all()):
        raise ValueError("Backtest requires finite, positive opening prices.")

    position = signals.reindex(dates).fillna(0).astype(int)
    turnover = position.diff().abs()
    turnover.iloc[0] = position.iloc[0]
    returns = (1 - cost * turnover) * (1 + position * (exit_price / entry - 1)) - 1
    if position.iloc[-1]:
        returns.iloc[-1] = (1 + returns.iloc[-1]) * (1 - cost) - 1
    trades = int(turnover.sum() + position.iloc[-1])

    equity = np.concatenate(([1.0], (1 + returns).cumprod().to_numpy()))
    cumulative = float(equity[-1] - 1)
    days = len(returns)
    annualised = float((1 + cumulative) ** (BACKTEST_TRADING_DAYS_PER_YEAR / days) - 1)
    volatility = float(returns.std(ddof=1) * np.sqrt(BACKTEST_TRADING_DAYS_PER_YEAR)) if days > 1 else 0.0
    sharpe = (
        float((returns.mean() * BACKTEST_TRADING_DAYS_PER_YEAR - BACKTEST_RISK_FREE_RATE) / volatility)
        if volatility > 0 else None
    )
    index = prices.index
    first = index.get_loc(dates[0])
    last = index.get_loc(dates[-1])
    return {
        "start": pd.Timestamp(index[first + 1]).date().isoformat(),
        "end": pd.Timestamp(index[last + 2]).date().isoformat(),
        "cumulative_return": cumulative,
        "benchmark_return": float(exit_price.iloc[-1] / entry.iloc[0] - 1),
        "annualised_return": annualised,
        "annualised_vol": volatility,
        "sharpe_ratio": sharpe,
        "max_drawdown": float((equity / np.maximum.accumulate(equity) - 1).min()),
        "win_rate": float((returns > 0).mean()),
        "total_trades": trades,
        "n_days": days,
        "transaction_cost": cost,
        "risk_free_rate": BACKTEST_RISK_FREE_RATE,
    }
