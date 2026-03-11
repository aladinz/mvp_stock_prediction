"""
monitor.py – ML system health monitoring for the stock prediction engine.

Tracks four diagnostic signals
--------------------------------
1. PREDICTION DISTRIBUTION
   Fraction of "up" predictions, mean/std confidence, skew – recorded after
   every daily prediction run.

2. FEATURE DRIFT
   Population Stability Index (PSI) and z-score of each feature's mean vs.
   the training-time baseline saved during the last retrain.
   PSI > DRIFT_PSI_THRESHOLD or |z| > DRIFT_ZSCORE_THRESHOLD triggers a WARNING.

3. MODEL ACCURACY OVER TIME
   After closing prices become available (next trading day), each prediction
   is resolved against the actual outcome.  Daily and rolling accuracy are
   appended to a log CSV.

4. PIPELINE RUN HEALTH
   Every job execution (daily predict, weekly retrain) is recorded with its
   wall-clock duration, status, and any error message.

Output files (all under config.MONITORING_DIR)
----------------------------------------------
  prediction_log.csv          – per-run aggregate prediction stats
  feature_stats.csv           – per-run per-feature statistics
  feature_baseline.csv        – training-set baseline feature stats (reference)
  accuracy_log.csv            – daily prediction accuracy history
  pipeline_runs.csv           – job run history
  dashboard_YYYY-MM-DD.png    – 4-panel matplotlib summary dashboard
  feature_drift_YYYY-MM-DD.png – horizontal-bar drift heatmap

Public API
----------
save_feature_baseline(X_train)                → Path
log_predictions(preds_df, run_date)           → dict
log_feature_stats(ticker_dfs, run_date)       → pd.DataFrame
check_feature_drift(run_date)                 → pd.DataFrame
update_accuracy(preds_df, ticker_dfs)         → dict | None
update_accuracy_from_files(ticker_dfs, ...)   → dict | None
log_pipeline_run(job, status, duration, err)  → Path
build_dashboard(run_date, show)               → Path
"""

import logging
from datetime import date, timedelta
from math import erf, sqrt as _sqrt
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from stock_prediction_engine import config
from stock_prediction_engine import feature_engineering as fe

logger = logging.getLogger(__name__)


# ── Module-level paths (resolved once) ───────────────────────────────────────

_MON_DIR: Path = config.MONITORING_DIR

PREDICTION_LOG   = _MON_DIR / "prediction_log.csv"
FEATURE_STATS    = _MON_DIR / "feature_stats.csv"
FEATURE_BASELINE = _MON_DIR / "feature_baseline.csv"
ACCURACY_LOG     = _MON_DIR / "accuracy_log.csv"
PIPELINE_LOG     = _MON_DIR / "pipeline_runs.csv"

# Columns excluded when computing feature statistics (non-features)
_NON_FEATURE_COLS = {"open", "high", "low", "close", "volume", "target", "ticker"}


# ── Feature baseline ──────────────────────────────────────────────────────────


def save_feature_baseline(X_train: pd.DataFrame) -> Path:
    """Save per-feature descriptive statistics from the training feature matrix.

    Call once per retrain.  The saved stats become the reference distribution
    used later by :func:`check_feature_drift`.

    Parameters
    ----------
    X_train :
        Feature matrix (rows = observations, columns = feature names) as
        passed to the model.  Must not contain the target or ticker columns.

    Returns
    -------
    Path
        Location of the saved CSV (``FEATURE_BASELINE``).
    """
    _ensure_dir()
    stats = _compute_stats_df(X_train)
    stats.to_csv(FEATURE_BASELINE, index=True)
    logger.info("[monitor] Feature baseline saved → %s  (%d features)", FEATURE_BASELINE, len(stats))
    return FEATURE_BASELINE


# ── Prediction distribution ───────────────────────────────────────────────────


def log_predictions(
    preds_df: pd.DataFrame,
    run_date: Optional[str] = None,
) -> dict:
    """Append aggregate prediction statistics to the prediction log.

    Parameters
    ----------
    preds_df :
        Output of ``Predictor.predict_latest()``.  Must contain columns
        ``direction``, ``prob_up``, and ``confidence``.
    run_date :
        ISO date string (``YYYY-MM-DD``).  Defaults to today.

    Returns
    -------
    dict
        The stats record that was appended, or ``{}`` if preds_df is empty.
    """
    _ensure_dir()
    run_date = run_date or date.today().isoformat()

    if preds_df.empty:
        logger.warning("[monitor] log_predictions: empty DataFrame – nothing logged")
        return {}

    n_total = len(preds_df)
    n_up    = int((preds_df["direction"] == "up").sum())

    record = {
        "run_date":        run_date,
        "n_tickers":       n_total,
        "n_up":            n_up,
        "n_down":          n_total - n_up,
        "pct_up":          round(n_up / n_total, 4),
        "mean_prob_up":    round(float(preds_df["prob_up"].mean()),    4),
        "std_prob_up":     round(float(preds_df["prob_up"].std()),     4),
        "mean_confidence": round(float(preds_df["confidence"].mean()), 4),
        "max_confidence":  round(float(preds_df["confidence"].max()),  4),
        "min_confidence":  round(float(preds_df["confidence"].min()),  4),
    }

    _append_csv(PREDICTION_LOG, record)
    logger.info(
        "[monitor] Predictions  up=%d/%d (%.0f%%)  mean_conf=%.3f",
        n_up, n_total, record["pct_up"] * 100, record["mean_confidence"],
    )
    return record


# ── Feature statistics & drift ────────────────────────────────────────────────


def log_feature_stats(
    ticker_dfs: dict[str, pd.DataFrame],
    run_date: Optional[str] = None,
) -> pd.DataFrame:
    """Compute and persist live feature distributions for drift monitoring.

    Runs ``fe.add_features()`` on every ticker, discards non-feature columns,
    stacks all complete rows, and saves per-feature descriptive statistics.

    Parameters
    ----------
    ticker_dfs :
        Dict mapping ticker symbol → raw OHLCV DataFrame (output of
        ``DataLoader.fetch()``).
    run_date :
        ISO date string.  Defaults to today.

    Returns
    -------
    pd.DataFrame
        Per-feature stats for this run (same schema as ``FEATURE_BASELINE``
        plus a ``run_date`` and ``feature`` column).
    """
    _ensure_dir()
    run_date = run_date or date.today().isoformat()

    frames: list[pd.DataFrame] = []
    for ticker, raw_df in ticker_dfs.items():
        try:
            enriched  = fe.add_features(raw_df)
            feat_cols = [c for c in enriched.columns if c not in _NON_FEATURE_COLS]
            clean     = enriched[feat_cols].dropna(how="any")
            if not clean.empty:
                frames.append(clean)
        except Exception as exc:
            logger.warning("[monitor] log_feature_stats: skipping %s – %s", ticker, exc)

    if not frames:
        logger.warning("[monitor] log_feature_stats: no feature data – nothing logged")
        return pd.DataFrame()

    combined = pd.concat(frames, ignore_index=True)
    stats    = _compute_stats_df(combined)
    stats.insert(0, "run_date", run_date)
    stats.reset_index(names="feature", inplace=True)

    # Append to cumulative multi-run log
    existing = _load_csv_safe(FEATURE_STATS)
    pd.concat([existing, stats], ignore_index=True).to_csv(FEATURE_STATS, index=False)

    logger.info(
        "[monitor] Feature stats logged  features=%d  observations=%d",
        len(stats), len(combined),
    )
    return stats


def check_feature_drift(run_date: Optional[str] = None) -> pd.DataFrame:
    """Compare the most recent feature stats against the training baseline.

    Computes two drift metrics per feature:

    *  **z-score** – ``(live_mean − baseline_mean) / baseline_std``.
       A large absolute value indicates the mean has shifted.
    *  **PSI** – Population Stability Index approximated from a Gaussian model
       fit to mean/std.  PSI > 0.2 typically indicates significant population
       shift; 0.1–0.2 is moderate.

    Features breaching either threshold get ``alert = True`` and emit
    a ``WARNING`` log line.

    Returns
    -------
    pd.DataFrame
        Columns: feature, bl_mean, bl_std, cur_mean, cur_std, z_mean, psi, alert.
        Empty if baseline or current stats are unavailable.
    """
    run_date = run_date or date.today().isoformat()

    if not FEATURE_BASELINE.exists():
        logger.warning(
            "[monitor] check_feature_drift: baseline missing – "
            "call save_feature_baseline() after next retrain"
        )
        return pd.DataFrame()

    if not FEATURE_STATS.exists():
        logger.warning("[monitor] check_feature_drift: no live feature stats logged yet")
        return pd.DataFrame()

    baseline   = pd.read_csv(FEATURE_BASELINE, index_col=0)
    all_stats  = pd.read_csv(FEATURE_STATS)

    # Use today's run if available, otherwise the most recent
    todays = all_stats[all_stats["run_date"] == run_date]
    latest = todays if not todays.empty else (
        all_stats.sort_values("run_date").groupby("feature").last().reset_index()
    )
    if "feature" in latest.columns:
        latest = latest.set_index("feature")

    common = baseline.index.intersection(latest.index)
    if common.empty:
        logger.warning("[monitor] check_feature_drift: no features in common between baseline and live stats")
        return pd.DataFrame()

    bl  = baseline.loc[common]
    cur = latest.loc[common]

    records = []
    for feat in common:
        bl_mean  = float(bl.loc[feat, "mean"])
        bl_std   = float(bl.loc[feat, "std"])
        cur_mean = float(cur.loc[feat, "mean"]) if "mean" in cur.columns else float("nan")
        cur_std  = float(cur.loc[feat, "std"])  if "std"  in cur.columns else float("nan")

        z  = (cur_mean - bl_mean) / (bl_std + 1e-10)
        psi = _psi_approx(bl_mean, bl_std, cur_mean, cur_std)

        records.append({
            "feature":  feat,
            "bl_mean":  round(bl_mean,  4),
            "bl_std":   round(bl_std,   4),
            "cur_mean": round(cur_mean, 4),
            "cur_std":  round(cur_std,  4),
            "z_mean":   round(z,        3),
            "psi":      round(psi,      4),
            "alert":    (abs(z) > config.DRIFT_ZSCORE_THRESHOLD) or
                        (psi    > config.DRIFT_PSI_THRESHOLD),
            "run_date": run_date,
        })

    drift_df = pd.DataFrame(records)
    n_alerts = int(drift_df["alert"].sum())

    if n_alerts:
        flagged = drift_df[drift_df["alert"]]["feature"].tolist()
        logger.warning(
            "[monitor] DRIFT ALERT  %d/%d features out-of-range: %s",
            n_alerts, len(drift_df), flagged,
        )
    else:
        logger.info(
            "[monitor] Feature drift OK – all %d features within thresholds", len(drift_df)
        )

    return drift_df


# ── Model accuracy over time ──────────────────────────────────────────────────


def update_accuracy(
    preds_df: pd.DataFrame,
    ticker_dfs: dict[str, pd.DataFrame],
) -> Optional[dict]:
    """Resolve a set of predictions against their actual outcomes.

    Each prediction's ``pred_date`` must now have closed.  The function finds
    actual close prices in ``ticker_dfs``, computes whether the close was
    higher ("up") or lower/equal ("down") relative to the prior ``date``,
    then compares against the model direction.

    Parameters
    ----------
    preds_df :
        Predictions produced on a *previous* run whose ``pred_date`` is in
        the past (i.e., that day has now closed).  Typically yesterday's CSV.
    ticker_dfs :
        Current OHLCV data covering both ``date`` and ``pred_date`` rows.

    Returns
    -------
    dict | None
        Accuracy stats (run_date, n_predictions, n_correct, accuracy,
        rolling_accuracy), or ``None`` if resolution failed for all tickers.
    """
    _ensure_dir()
    if preds_df.empty:
        return None

    resolved: list[dict] = []
    for _, row in preds_df.iterrows():
        ticker    = row["ticker"]
        obs_ts    = pd.Timestamp(row["date"])
        pred_ts   = pd.Timestamp(row["pred_date"])
        raw       = ticker_dfs.get(ticker)
        if raw is None:
            continue
        try:
            actual = _resolve_direction(raw, obs_ts, pred_ts)
        except Exception as exc:
            logger.debug("[monitor] update_accuracy: skip %s – %s", ticker, exc)
            continue
        if actual is None:
            continue
        resolved.append({
            "ticker":        ticker,
            "date":          row["date"],
            "pred_date":     row["pred_date"],
            "predicted":     row["direction"],
            "actual":        actual,
            "correct":       int(row["direction"] == actual),
            "prob_up":       row["prob_up"],
            "confidence":    row["confidence"],
            "resolved_date": date.today().isoformat(),
        })

    if not resolved:
        logger.info("[monitor] update_accuracy: no resolvable predictions for today")
        return None

    df       = pd.DataFrame(resolved)
    accuracy = float(df["correct"].mean())
    run_date = str(preds_df["date"].iloc[0]) if "date" in preds_df.columns else date.today().isoformat()

    stats: dict = {
        "run_date":      run_date,
        "n_predictions": len(df),
        "n_correct":     int(df["correct"].sum()),
        "accuracy":      round(accuracy, 4),
    }

    # Rolling accuracy from history
    history = _load_csv_safe(ACCURACY_LOG)
    updated = pd.concat([history, pd.DataFrame([stats])], ignore_index=True)
    n_window = config.ACCURACY_ROLLING_WINDOW
    stats["rolling_accuracy"] = round(
        float(updated["accuracy"].tail(n_window).mean()), 4
    )

    _append_csv(ACCURACY_LOG, stats)
    logger.info(
        "[monitor] Accuracy  %d/%d correct (%.1f%%)  rolling-%d=%.1f%%",
        stats["n_correct"], stats["n_predictions"],
        accuracy * 100,
        n_window, stats["rolling_accuracy"] * 100,
    )
    return stats


def update_accuracy_from_files(
    ticker_dfs: dict[str, pd.DataFrame],
    predictions_dir: Optional[Path] = None,
    lookback_days: int = 1,
) -> Optional[dict]:
    """Load yesterday's predictions CSV then call :func:`update_accuracy`.

    Convenience wrapper used by the scheduler so it doesn't need to carry
    the previous run's DataFrame in memory.

    Parameters
    ----------
    ticker_dfs      Current OHLCV data (covers yesterday + today).
    predictions_dir Override for the predictions directory.
    lookback_days   How many days back to look for the predictions file (1 = yesterday).
    """
    pred_dir    = predictions_dir or config.PREDICTIONS_DIR
    target_date = (date.today() - timedelta(days=lookback_days)).isoformat()
    pred_file   = pred_dir / f"predictions_{target_date}.csv"

    if not pred_file.exists():
        logger.info("[monitor] update_accuracy_from_files: no predictions file for %s", target_date)
        return None

    preds_df = pd.read_csv(pred_file)
    return update_accuracy(preds_df, ticker_dfs)


# ── Pipeline run health ───────────────────────────────────────────────────────


def log_pipeline_run(
    job_name: str,
    status: str,
    duration_s: float,
    error_msg: Optional[str] = None,
    run_date: Optional[str] = None,
) -> Path:
    """Append a pipeline execution record to the run-history CSV.

    Parameters
    ----------
    job_name    Name of the pipeline stage, e.g. ``"daily_predict"``.
    status      ``"success"`` or ``"failed"``.
    duration_s  Wall-clock execution time in seconds.
    error_msg   First line of exception / traceback (truncated to 200 chars).
    run_date    ISO date string.  Defaults to today.

    Returns
    -------
    Path
        Location of ``PIPELINE_LOG``.
    """
    _ensure_dir()
    record = {
        "run_date":   run_date or date.today().isoformat(),
        "job_name":   job_name,
        "status":     status,
        "duration_s": round(duration_s, 2),
        "error_msg":  (error_msg or "")[:200],
    }
    _append_csv(PIPELINE_LOG, record)

    if status == "failed":
        logger.error(
            "[monitor] Pipeline FAILED  job=%s  duration=%.1fs  err=%s",
            job_name, duration_s, error_msg,
        )
    else:
        logger.info(
            "[monitor] Pipeline OK  job=%s  duration=%.1fs", job_name, duration_s
        )
    return PIPELINE_LOG


# ── Dashboard ─────────────────────────────────────────────────────────────────


def build_dashboard(run_date: Optional[str] = None, show: bool = False) -> Path:
    """Generate a 4-panel monitoring dashboard and a feature drift heatmap.

    Dashboard panels
    ----------------
    [top-left]     Prediction distribution over time (% up vs down stacked bar)
    [top-right]    Mean prediction confidence over time
    [bottom-left]  Daily and rolling-N model accuracy over time
    [bottom-right] Pipeline run health (success vs failed counts per day)

    Separate drift figure: horizontal bar charts for z-score and PSI per feature.

    Parameters
    ----------
    run_date    ISO date string used in the filename.  Defaults to today.
    show        If True, open the dashboard in a subprocess viewer (dev only).

    Returns
    -------
    Path
        Dashboard PNG path.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.gridspec as gridspec

    _ensure_dir()
    run_date = run_date or date.today().isoformat()

    fig = plt.figure(figsize=(16, 10))
    fig.suptitle(
        f"Stock Prediction Engine – Monitoring Dashboard  ({run_date})",
        fontsize=13, fontweight="bold", y=0.98,
    )
    gs = gridspec.GridSpec(2, 2, figure=fig, hspace=0.48, wspace=0.35)

    # ── Panel 1: Prediction distribution over time ────────────────────────────
    ax1 = fig.add_subplot(gs[0, 0])
    pred_log = _load_csv_safe(PREDICTION_LOG)
    if not pred_log.empty and "run_date" in pred_log.columns:
        pred_log = pred_log.sort_values("run_date").tail(30).reset_index(drop=True)
        x        = list(range(len(pred_log)))
        pct_up   = pred_log["pct_up"].values
        ax1.bar(x, pct_up,       color="#4CAF50", alpha=0.75, label="Up")
        ax1.bar(x, 1 - pct_up,  bottom=pct_up, color="#F44336", alpha=0.75, label="Down")
        ax1.axhline(0.5, color="#333333", linestyle="--", linewidth=0.8, alpha=0.6)
        ax1.set_ylim(0, 1)
        _set_date_ticks(ax1, x, pred_log["run_date"].tolist())
        ax1.set_ylabel("Fraction")
        ax1.legend(fontsize=8, loc="upper right")
    else:
        _placeholder(ax1, "No prediction data yet")
    ax1.set_title("Prediction Distribution (Up / Down)", fontsize=10)

    # ── Panel 2: Confidence over time ─────────────────────────────────────────
    ax2 = fig.add_subplot(gs[0, 1])
    if not pred_log.empty and "mean_confidence" in pred_log.columns:
        x = list(range(len(pred_log)))
        ax2.plot(x, pred_log["mean_confidence"], color="#2196F3", linewidth=2, label="Mean")
        if "std_prob_up" in pred_log.columns:
            lo = pred_log["mean_confidence"] - pred_log["std_prob_up"]
            hi = pred_log["mean_confidence"] + pred_log["std_prob_up"]
            ax2.fill_between(x, lo, hi, alpha=0.18, color="#2196F3")
        ax2.set_ylim(0, 1)
        _set_date_ticks(ax2, x, pred_log["run_date"].tolist())
        ax2.set_ylabel("Confidence")
        ax2.legend(fontsize=8)
    else:
        _placeholder(ax2, "No confidence data yet")
    ax2.set_title("Mean Prediction Confidence Over Time", fontsize=10)

    # ── Panel 3: Accuracy over time ───────────────────────────────────────────
    ax3 = fig.add_subplot(gs[1, 0])
    acc_log = _load_csv_safe(ACCURACY_LOG)
    if not acc_log.empty and "accuracy" in acc_log.columns:
        acc_log = acc_log.sort_values("run_date").tail(60).reset_index(drop=True)
        x = list(range(len(acc_log)))
        ax3.bar(x, acc_log["accuracy"], color="#FF9800", alpha=0.65, label="Daily")
        if "rolling_accuracy" in acc_log.columns:
            ax3.plot(
                x, acc_log["rolling_accuracy"],
                color="#E91E63", linewidth=2,
                label=f"Rolling-{config.ACCURACY_ROLLING_WINDOW}",
            )
        ax3.axhline(0.5, color="#333333", linestyle="--", linewidth=0.8, alpha=0.6, label="50% baseline")
        ax3.set_ylim(0, 1)
        _set_date_ticks(ax3, x, acc_log["run_date"].tolist())
        ax3.set_ylabel("Accuracy")
        ax3.legend(fontsize=8)
    else:
        _placeholder(ax3, "No accuracy data yet")
    ax3.set_title("Model Accuracy Over Time", fontsize=10)

    # ── Panel 4: Pipeline run health ──────────────────────────────────────────
    ax4 = fig.add_subplot(gs[1, 1])
    run_log = _load_csv_safe(PIPELINE_LOG)
    if not run_log.empty and "status" in run_log.columns:
        run_log = run_log.tail(200)
        by_date = (
            run_log.groupby(["run_date", "status"])
            .size()
            .unstack(fill_value=0)
            .tail(30)
        )
        x       = list(range(len(by_date)))
        labels4 = by_date.index.tolist()
        if "success" in by_date.columns:
            ax4.bar(x, by_date["success"].values, color="#4CAF50", alpha=0.8, label="Success")
        if "failed" in by_date.columns:
            bottom = by_date.get("success", pd.Series([0] * len(by_date))).values
            ax4.bar(x, by_date["failed"].values, bottom=bottom, color="#F44336", alpha=0.8, label="Failed")
        _set_date_ticks(ax4, x, labels4)
        ax4.set_ylabel("Run count")
        ax4.legend(fontsize=8)
    else:
        _placeholder(ax4, "No pipeline run data yet")
    ax4.set_title("Pipeline Run Health", fontsize=10)

    # ── Save ──────────────────────────────────────────────────────────────────
    out = _MON_DIR / f"dashboard_{run_date}.png"
    fig.savefig(out, dpi=120, bbox_inches="tight")
    plt.close(fig)
    logger.info("[monitor] Dashboard saved → %s", out)

    # Feature drift heatmap (best-effort; no crash if baseline is missing)
    try:
        _build_drift_heatmap(run_date)
    except Exception as exc:
        logger.warning("[monitor] Drift heatmap skipped – %s", exc)

    if show:
        import subprocess, sys
        subprocess.Popen(  # noqa: S603
            [sys.executable, "-c",
             f"import matplotlib.pyplot as p,matplotlib.image as i;"
             f"p.imshow(i.imread(r'{out}')); p.axis('off'); p.show()"]
        )
    return out


def _build_drift_heatmap(run_date: str) -> Optional[Path]:
    """Generate a horizontal-bar feature drift figure and save as PNG."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    drift = check_feature_drift(run_date)
    if drift.empty:
        return None

    drift = (
        drift.copy()
        .assign(abs_z=lambda d: d["z_mean"].abs())
        .sort_values("abs_z", ascending=False)
        .head(30)
        .reset_index(drop=True)
    )

    n_feat = len(drift)
    fig, axes = plt.subplots(1, 2, figsize=(14, max(4, n_feat * 0.45 + 1.5)))
    fig.suptitle(f"Feature Drift Analysis  ({run_date})", fontsize=12, fontweight="bold")

    features = drift["feature"].tolist()
    y_pos    = list(range(n_feat))

    # ── Z-score panel ─────────────────────────────────────────────────────────
    ax = axes[0]
    z_colors = [
        "#F44336" if abs(z) > config.DRIFT_ZSCORE_THRESHOLD else "#4CAF50"
        for z in drift["z_mean"]
    ]
    ax.barh(y_pos, drift["z_mean"].values, color=z_colors, alpha=0.8)
    lim = config.DRIFT_ZSCORE_THRESHOLD
    ax.axvline(-lim, color="#333333", linestyle="--", linewidth=0.8, alpha=0.5)
    ax.axvline( lim, color="#333333", linestyle="--", linewidth=0.8, alpha=0.5)
    ax.set_yticks(y_pos)
    ax.set_yticklabels(features, fontsize=8)
    ax.set_xlabel("Z-score  (|z| > 3 = alert)")
    ax.set_title("Mean Feature Drift", fontsize=10)
    ax.invert_yaxis()

    # ── PSI panel ─────────────────────────────────────────────────────────────
    ax2 = axes[1]
    psi_colors = [
        "#F44336" if p > config.DRIFT_PSI_THRESHOLD else "#4CAF50"
        for p in drift["psi"]
    ]
    ax2.barh(y_pos, drift["psi"].values, color=psi_colors, alpha=0.8)
    ax2.axvline(config.DRIFT_PSI_THRESHOLD, color="#333333", linestyle="--", linewidth=0.8, alpha=0.5)
    ax2.set_yticks(y_pos)
    ax2.set_yticklabels(features, fontsize=8)
    ax2.set_xlabel("PSI  (> 0.2 = significant drift)")
    ax2.set_title("Population Stability Index", fontsize=10)
    ax2.invert_yaxis()

    out = _MON_DIR / f"feature_drift_{run_date}.png"
    fig.tight_layout()
    fig.savefig(out, dpi=120, bbox_inches="tight")
    plt.close(fig)
    logger.info("[monitor] Feature drift heatmap saved → %s", out)
    return out


# ── Internal helpers ──────────────────────────────────────────────────────────


def _ensure_dir() -> None:
    _MON_DIR.mkdir(parents=True, exist_ok=True)


def _compute_stats_df(df: pd.DataFrame) -> pd.DataFrame:
    """Return per-column descriptive statistics (mean, std, min, pctiles, max)."""
    stats = df.describe(percentiles=[0.25, 0.5, 0.75]).T
    stats.columns = [c.replace("%", "pct") for c in stats.columns]
    stats.index.name = "feature"
    return stats


def _psi_approx(
    bl_mean: float,
    bl_std: float,
    cur_mean: float,
    cur_std: float,
    n_bins: int = 10,
) -> float:
    """Approximate Population Stability Index via Gaussian bin approximation.

    Rather than requiring raw sample arrays (which are large and not stored),
    we model each distribution as Gaussian and compute expected vs actual bin
    probabilities from quantiles of the baseline.  This is a lightweight
    proxy that correctly identifies large distributional shifts.

    PSI interpretation: < 0.1 stable, 0.1–0.2 moderate, > 0.2 significant.
    """
    if bl_std < 1e-10:
        return 0.0

    # Build bin edges at uniform quantiles of the baseline distribution
    edges = np.linspace(bl_mean - 3 * bl_std, bl_mean + 3 * bl_std, n_bins + 1)

    def _bin_probs(mean: float, std: float) -> np.ndarray:
        if std < 1e-10:
            probs = np.full(n_bins, 1e-7)
            idx   = int(np.clip(np.searchsorted(edges, mean) - 1, 0, n_bins - 1))
            probs[idx] = 1.0 - (n_bins - 1) * 1e-7
            return probs
        z_lo = (edges[:-1] - mean) / std
        z_hi = (edges[1:]  - mean) / std
        probs = np.array([_ndtr(h) - _ndtr(l) for h, l in zip(z_hi, z_lo)])
        probs = np.clip(probs, 1e-7, None)
        return probs / probs.sum()

    try:
        p_exp = _bin_probs(bl_mean,  bl_std)
        p_act = _bin_probs(cur_mean, cur_std)
        psi   = float(np.sum((p_act - p_exp) * np.log(p_act / p_exp)))
    except Exception:
        psi = 0.0

    return max(0.0, round(psi, 6))


def _ndtr(x: float) -> float:
    """Standard normal CDF using stdlib math.erf – no scipy dependency."""
    return 0.5 * (1.0 + erf(x / _sqrt(2.0)))


def _resolve_direction(
    raw_df: pd.DataFrame,
    obs_ts: pd.Timestamp,
    pred_ts: pd.Timestamp,
) -> Optional[str]:
    """Return ``"up"`` or ``"down"`` for pred_ts close vs obs_ts close.

    Returns ``None`` if either timestamp is absent from raw_df.
    """
    idx = raw_df.index.normalize()
    obs_day  = obs_ts.normalize()
    pred_day = pred_ts.normalize()

    if obs_day not in idx or pred_day not in idx:
        return None

    close_obs  = float(raw_df.loc[idx == obs_day,  "close"].iloc[-1])
    close_pred = float(raw_df.loc[idx == pred_day, "close"].iloc[-1])
    return "up" if close_pred > close_obs else "down"


def _append_csv(path: Path, record: dict) -> None:
    """Write one record to a CSV, creating the header if the file is new."""
    pd.DataFrame([record]).to_csv(path, mode="a", header=not path.exists(), index=False)


def _load_csv_safe(path: Path) -> pd.DataFrame:
    """Load a CSV file; return empty DataFrame if the file does not exist."""
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception as exc:
        logger.warning("[monitor] Cannot load %s – %s", path, exc)
        return pd.DataFrame()


def _set_date_ticks(ax, x: list, labels: list, max_ticks: int = 6) -> None:
    """Set evenly spaced date tick labels, rotated for readability."""
    step = max(1, len(x) // max_ticks)
    ax.set_xticks(x[::step])
    ax.set_xticklabels(labels[::step], rotation=45, ha="right", fontsize=7)


def _placeholder(ax, text: str) -> None:
    ax.text(0.5, 0.5, text, ha="center", va="center",
            transform=ax.transAxes, color="grey", fontsize=9)
