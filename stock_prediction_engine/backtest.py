"""
backtest.py – Evaluate the prediction model as a long/cash trading strategy.

Strategy
--------
  * Each day, the model scores every ticker in the universe using features
    available before the open (no lookahead).
  * If prediction == 1 (up)  → allocate an equal capital share to that ticker.
  * If prediction == 0 (down) → hold cash for that ticker's slot.
  * Capital is rebalanced daily.
  * A round-trip transaction cost of BACKTEST_TRANSACTION_COST is applied
    whenever a position is opened or closed.

Metrics computed
----------------
  cumulative_return   – total portfolio growth over the backtest window
  annualised_return   – CAGR
  annualised_vol      – annualised std of daily portfolio returns
  sharpe_ratio        – (ann. return − risk_free_rate) / ann. vol
  max_drawdown        – largest peak-to-trough decline in the equity curve
  win_rate            – fraction of trading days with positive net return
  total_trades        – number of position changes (open + close events)
  n_days              – number of trading days in the backtest window

Also computes a buy-and-hold benchmark (equal-weighted, fully invested,
no transaction costs) for comparison.

Public API
----------
Backtester(model, feature_cols)
    .run(ticker_dfs)                → BacktestResult
    .print_summary(result)          → None
    .plot(result, save_dir)         → list[Path]   (equity curve + drawdown)

BacktestResult  – dataclass holding the portfolio series and all metrics.

Script usage
------------
    python -m stock_prediction_engine.backtest
"""

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from stock_prediction_engine import config
from stock_prediction_engine import feature_engineering as fe

logger = logging.getLogger(__name__)


# ── Result container ──────────────────────────────────────────────────────────


@dataclass
class BacktestResult:
    """All outputs from a single backtest run."""

    # Per-day portfolio value (normalised to 1.0 on day 0)
    equity_curve: pd.Series

    # Per-day drawdown from rolling-high-water-mark (values ≤ 0)
    drawdown_series: pd.Series

    # Buy-and-hold benchmark equity curve (equal-weighted, fully invested)
    benchmark_curve: pd.Series

    # Summary statistics
    metrics: dict

    # Per-day position matrix: index=date, columns=tickers, values={0,1}
    positions: pd.DataFrame = field(repr=False)

    # Per-day portfolio return (before fees)
    portfolio_returns: pd.Series = field(repr=False)


# ── Backtester ────────────────────────────────────────────────────────────────


class Backtester:
    """Simulate the model-driven long/cash strategy on historical data."""

    def __init__(
        self,
        model,
        feature_cols: list[str],
        transaction_cost: float = config.BACKTEST_TRANSACTION_COST,
        trading_days: int = config.BACKTEST_TRADING_DAYS_PER_YEAR,
        risk_free_rate: float = config.BACKTEST_RISK_FREE_RATE,
    ) -> None:
        self.model            = model
        self.feature_cols     = feature_cols
        self.transaction_cost = transaction_cost
        self.trading_days     = trading_days
        self.risk_free_rate   = risk_free_rate

    # ── Public ────────────────────────────────────────────────────────────────

    def run(self, ticker_dfs: dict[str, pd.DataFrame]) -> BacktestResult:
        """Execute the backtest across all tickers in *ticker_dfs*.

        Parameters
        ----------
        ticker_dfs : dict[str, pd.DataFrame]
            OHLCV DataFrames for each ticker (must cover the test period).

        Returns
        -------
        BacktestResult
        """
        tickers = list(ticker_dfs.keys())
        if not tickers:
            raise ValueError("ticker_dfs is empty – nothing to backtest.")

        # ── Step 1: build per-ticker forward returns and model signals ────────
        close_df     = self._align_closes(ticker_dfs)        # date × ticker
        fwd_ret_df   = close_df.pct_change().shift(-1)       # next-day return
        signal_df    = self._generate_signals(ticker_dfs, close_df.index)

        # Align on common dates (drop warm-up rows where signals are NaN)
        common_idx = signal_df.dropna(how="all").index
        signal_df  = signal_df.loc[common_idx]
        fwd_ret_df = fwd_ret_df.loc[common_idx]

        # Drop the last row: no forward return available
        signal_df  = signal_df.iloc[:-1]
        fwd_ret_df = fwd_ret_df.iloc[:-1]

        # ── Step 2: compute daily portfolio return ────────────────────────────
        n_tickers     = len(tickers)
        weight        = 1.0 / n_tickers         # equal capital per slot

        # Number of longs changes daily → compute turnover per ticker
        prev_signals  = signal_df.shift(1).fillna(0)
        trades        = (signal_df != prev_signals).astype(float)
        # cost = transaction_cost applied to the fraction of capital that changes
        daily_cost    = trades.mul(weight).mul(self.transaction_cost).sum(axis=1)

        # Gross portfolio return = equal-weight sum of chosen positions' returns
        gross_ret     = signal_df.mul(fwd_ret_df).mul(weight).sum(axis=1)
        net_ret       = gross_ret - daily_cost

        # ── Step 3: equity curve and benchmark ───────────────────────────────
        equity_curve    = (1 + net_ret).cumprod()
        equity_curve    = pd.concat([pd.Series([1.0], index=[equity_curve.index[0]
                                    - pd.tseries.offsets.BDay(1)]), equity_curve])

        bh_ret          = fwd_ret_df.mul(weight).sum(axis=1)
        benchmark_curve = (1 + bh_ret).cumprod()
        benchmark_curve = pd.concat([pd.Series([1.0], index=[benchmark_curve.index[0]
                                     - pd.tseries.offsets.BDay(1)]), benchmark_curve])

        drawdown_series = self._drawdown(equity_curve)

        # ── Step 4: metrics ───────────────────────────────────────────────────
        metrics = self._compute_metrics(net_ret, equity_curve, drawdown_series, trades)

        logger.info("Backtest complete: %s", metrics)

        return BacktestResult(
            equity_curve     = equity_curve,
            drawdown_series  = drawdown_series,
            benchmark_curve  = benchmark_curve,
            metrics          = metrics,
            positions        = signal_df,
            portfolio_returns = net_ret,
        )

    def print_summary(self, result: BacktestResult) -> None:
        """Print a formatted backtest summary to stdout."""
        m = result.metrics
        bh_ret = result.benchmark_curve.iloc[-1] - 1

        print("\n" + "═" * 55)
        print("  Backtest Summary")
        print("═" * 55)
        print(f"  {'Days simulated':<28} {m['n_days']}")
        print(f"  {'Total trades':<28} {m['total_trades']}")
        print("─" * 55)
        print(f"  {'Cumulative return':<28} {m['cumulative_return']:>8.2%}")
        print(f"  {'Buy-and-hold return':<28} {bh_ret:>8.2%}  (benchmark)")
        print(f"  {'Annualised return':<28} {m['annualised_return']:>8.2%}")
        print(f"  {'Annualised volatility':<28} {m['annualised_vol']:>8.2%}")
        print(f"  {'Sharpe ratio':<28} {m['sharpe_ratio']:>8.3f}")
        print(f"  {'Max drawdown':<28} {m['max_drawdown']:>8.2%}")
        print(f"  {'Win rate':<28} {m['win_rate']:>8.2%}")
        print("═" * 55)

    def plot(
        self,
        result: BacktestResult,
        save_dir: Optional[Path] = None,
        show: bool = False,
    ) -> list[Path]:
        """Generate equity curve and drawdown charts.

        Parameters
        ----------
        result   : BacktestResult from run()
        save_dir : directory to save PNG files; defaults to config.BACKTEST_PLOTS_DIR
        show     : if True, call plt.show() (useful in notebooks)

        Returns
        -------
        list of saved file paths
        """
        try:
            import matplotlib
            matplotlib.use("Agg")          # non-interactive backend – safe in scripts
            import matplotlib.pyplot as plt
            import matplotlib.ticker as mticker
        except ImportError:
            logger.warning("matplotlib not installed – skipping plots")
            return []

        save_path = Path(save_dir) if save_dir else config.BACKTEST_PLOTS_DIR
        save_path.mkdir(parents=True, exist_ok=True)
        saved: list[Path] = []

        # ── Figure 1: equity curve ────────────────────────────────────────────
        fig, ax = plt.subplots(figsize=(12, 5))
        ax.plot(result.equity_curve.index,   result.equity_curve.values,
                label="Strategy", color="#2979FF", linewidth=1.8)
        ax.plot(result.benchmark_curve.index, result.benchmark_curve.values,
                label="Buy & Hold", color="#FF6D00", linewidth=1.2, linestyle="--")
        ax.set_title("Equity Curve – Strategy vs Buy & Hold", fontsize=13)
        ax.set_ylabel("Portfolio Value (normalised)")
        ax.set_xlabel("Date")
        ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.2f}x"))
        ax.legend()
        ax.grid(True, alpha=0.3)
        fig.tight_layout()

        equity_path = save_path / "equity_curve.png"
        fig.savefig(equity_path, dpi=150)
        plt.close(fig)
        saved.append(equity_path)
        logger.info("Equity curve saved → %s", equity_path)

        # ── Figure 2: drawdown ────────────────────────────────────────────────
        fig, ax = plt.subplots(figsize=(12, 4))
        ax.fill_between(
            result.drawdown_series.index,
            result.drawdown_series.values,
            0,
            color="#D32F2F",
            alpha=0.6,
            label="Drawdown",
        )
        ax.set_title("Drawdown from Peak", fontsize=13)
        ax.set_ylabel("Drawdown")
        ax.set_xlabel("Date")
        ax.yaxis.set_major_formatter(mticker.PercentFormatter(xmax=1.0))
        ax.legend()
        ax.grid(True, alpha=0.3)
        fig.tight_layout()

        dd_path = save_path / "drawdown.png"
        fig.savefig(dd_path, dpi=150)
        plt.close(fig)
        saved.append(dd_path)
        logger.info("Drawdown chart saved → %s", dd_path)

        if show:
            import matplotlib.pyplot as _plt
            _plt.show()

        return saved

    # ── Internal helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _align_closes(ticker_dfs: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Build a date-aligned close-price matrix (date × ticker)."""
        closes = {t: df["close"] for t, df in ticker_dfs.items()}
        df = pd.DataFrame(closes)
        df.sort_index(inplace=True)
        # Forward-fill at most 1 day for minor gaps (e.g. staggered holidays)
        df.ffill(limit=1, inplace=True)
        return df

    def _generate_signals(
        self,
        ticker_dfs: dict[str, pd.DataFrame],
        date_index: pd.DatetimeIndex,
    ) -> pd.DataFrame:
        """For every date in *date_index* and every ticker, predict 0 or 1.

        Signals are computed from features available *before* that day's close
        (the feature set uses shift(1) internally, so day-T features only
        incorporate up-to day T-1 prices).
        """
        signals: dict[str, pd.Series] = {}

        for ticker, raw_df in ticker_dfs.items():
            try:
                feat_df = fe.add_features(raw_df)[self.feature_cols]
                # Drop any row where a feature is NaN
                feat_df = feat_df.dropna()
                if feat_df.empty:
                    logger.warning("No complete feature rows for %s – skipping", ticker)
                    continue

                probs = self.model.predict_proba(feat_df)[:, 1]
                signals[ticker] = pd.Series(
                    (probs >= 0.5).astype(int),
                    index=feat_df.index,
                    name=ticker,
                )
            except Exception as exc:
                logger.warning("Signal generation failed for %s: %s", ticker, exc)

        if not signals:
            raise RuntimeError("No signals generated – check model and feature columns.")

        return pd.DataFrame(signals).reindex(date_index)

    def _compute_metrics(
        self,
        net_ret: pd.Series,
        equity_curve: pd.Series,
        drawdown: pd.Series,
        trades: pd.DataFrame,
    ) -> dict:
        ann = self.trading_days
        rf  = self.risk_free_rate

        cumulative_return  = float(equity_curve.iloc[-1] - 1)
        n_days             = len(net_ret)
        annualised_return  = float((1 + cumulative_return) ** (ann / max(n_days, 1)) - 1)
        annualised_vol     = float(net_ret.std() * np.sqrt(ann))
        sharpe             = ((annualised_return - rf) / annualised_vol
                              if annualised_vol > 0 else 0.0)
        max_dd             = float(drawdown.min())
        win_rate           = float((net_ret > 0).mean())
        # A "trade" is any day where at least one position changed
        total_trades       = int((trades.sum(axis=1) > 0).sum())

        return {
            "cumulative_return": round(cumulative_return, 4),
            "annualised_return": round(annualised_return, 4),
            "annualised_vol":    round(annualised_vol,    4),
            "sharpe_ratio":      round(sharpe,            4),
            "max_drawdown":      round(max_dd,            4),
            "win_rate":          round(win_rate,          4),
            "total_trades":      total_trades,
            "n_days":            n_days,
        }

    @staticmethod
    def _drawdown(equity_curve: pd.Series) -> pd.Series:
        """Compute the drawdown series (peak-to-trough, ≤ 0) from an equity curve."""
        rolling_max = equity_curve.cummax()
        return (equity_curve - rolling_max) / rolling_max


# ── Script entry point ────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from stock_prediction_engine.data_loader import DataLoader
    from stock_prediction_engine.dataset_builder import DatasetBuilder
    from stock_prediction_engine.train_model import load_model

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    # ── Load model and derive feature columns from the trained booster ────────
    model        = load_model()
    feature_cols = model.feature_name_

    # ── Download test-period data ─────────────────────────────────────────────
    loader = DataLoader()
    logger.info("Downloading test-period data (%s → today) …", config.TEST_START)
    ticker_dfs = loader.fetch(config.TICKERS, config.TEST_START, "2026-12-31")

    if not ticker_dfs:
        logger.error("No data downloaded. Exiting.")
        sys.exit(1)

    # ── Run backtest ──────────────────────────────────────────────────────────
    bt     = Backtester(model, feature_cols)
    result = bt.run(ticker_dfs)

    bt.print_summary(result)

    saved = bt.plot(result)
    if saved:
        for p in saved:
            print(f"  Chart saved → {p}")

    sys.exit(0)
