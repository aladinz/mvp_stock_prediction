"""
Central configuration for the stock prediction engine.
Edit this file to change universe, date range, feature params, and model settings.
"""

from pathlib import Path

# ── Paths ────────────────────────────────────────────────────────────────────

ROOT_DIR   = Path(__file__).resolve().parent
MODELS_DIR = ROOT_DIR / "artifacts"
MODELS_DIR.mkdir(exist_ok=True)

MODEL_PATH = MODELS_DIR / "lgbm_model.joblib"

# ── Output directories (created on first use) ─────────────────────────────────
PREDICTIONS_DIR = ROOT_DIR / "predictions"
LOGS_DIR        = ROOT_DIR / "logs"

PREDICTIONS_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)

# ── Scheduler settings ────────────────────────────────────────────────────────

# Weekday time (HH:MM, 24-h, local clock) to run the daily prediction job.
# 18:30 = after NYSE close (16:00 ET) + data propagation delay.
SCHEDULE_DAILY_TIME   = "18:30"

# Day of week and time for the weekly retrain job (0=Mon … 6=Sun).
SCHEDULE_RETRAIN_DOW  = 6          # Sunday
SCHEDULE_RETRAIN_TIME = "02:00"

# How many calendar days of history to fetch for the daily prediction window.
# 150 days covers the longest rolling feature window (50-day SMA + buffer).
PREDICT_LOOKBACK_DAYS = 150

# How many calendar days of history to fetch for a full retrain.
# Pulls from TRAIN_START forward so the full dataset is always fresh.
RETRAIN_LOOKBACK_DAYS = None       # None → use TRAIN_START

# ── Universe ─────────────────────────────────────────────────────────────────

_TICKER_FILE = ROOT_DIR.parent / "stock_prediction_list.txt"
_DEFAULT_TICKERS = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META",
    "NVDA", "TSLA", "JPM",  "JNJ",  "V",
]

def _load_tickers() -> list[str]:
    """Load tickers from stock_prediction_list.txt, or return built-in defaults."""
    if _TICKER_FILE.exists():
        tickers = [
            line.strip().upper()
            for line in _TICKER_FILE.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        if tickers:
            return tickers
    return list(_DEFAULT_TICKERS)

TICKERS = _load_tickers()

# ── Date range ───────────────────────────────────────────────────────────────

TRAIN_START = "2022-01-01"
TRAIN_END   = "2024-12-31"   # last day of training window (inclusive)
TEST_START  = "2025-01-01"

# ── Feature parameters ───────────────────────────────────────────────────────

MOMENTUM_WINDOWS   = [5, 10]          # look-back days for momentum features
MA_WINDOWS         = [10, 20, 50]     # simple moving-average windows
VOLATILITY_WINDOW  = 20               # rolling std window for realised vol

# ── Model parameters (LightGBM) ──────────────────────────────────────────────

LGBM_PARAMS: dict = {
    "n_estimators":    300,
    "learning_rate":   0.05,
    "max_depth":       4,
    "num_leaves":      31,
    "min_child_samples": 40,
    "subsample":       0.8,
    "colsample_bytree": 0.8,
    "class_weight":   "balanced",
    "random_state":    42,
    "verbose":        -1,
}

# ── Dataset split ────────────────────────────────────────────────────────────

# Fraction of training data reserved for validation (early-stopping, etc.)
VALIDATION_FRACTION = 0.15

# ── Walk-forward validation ───────────────────────────────────────────────────

# Number of expanding-window folds for walk-forward cross-validation
WFV_N_FOLDS = 5

# Minimum number of training rows required before the first fold
WFV_MIN_TRAIN_SIZE = 200

# ── Hyperparameter search space (used by tune_hyperparameters) ───────────────

LGBM_PARAM_GRID: dict = {
    "n_estimators":      [100, 200, 300],
    "learning_rate":     [0.01, 0.05, 0.1],
    "max_depth":         [3, 4, 6],
    "num_leaves":        [15, 31, 63],
    "min_child_samples": [20, 40, 80],
    "subsample":         [0.7, 0.8, 1.0],
    "colsample_bytree":  [0.7, 0.8, 1.0],
}

# Number of random combinations to try during hyperparameter search
LGBM_TUNE_N_ITER = 20

# Random seed – ensures reproducibility across tuning, splits, and model init
RANDOM_SEED = 42

# ── Backtesting ───────────────────────────────────────────────────────────────

# One-way transaction cost applied on every position change (entry + exit)
BACKTEST_TRANSACTION_COST = 0.001   # 0.1 %

# Annualisation factor (trading days per year)
BACKTEST_TRADING_DAYS_PER_YEAR = 252

# Risk-free rate used for Sharpe ratio (annualised)
BACKTEST_RISK_FREE_RATE = 0.05

# Directory where backtest charts are saved
BACKTEST_PLOTS_DIR = MODELS_DIR / "backtest_plots"

# ── Monitoring ────────────────────────────────────────────────────────────────

# Root directory for all monitoring outputs (CSV logs + images)
MONITORING_DIR = ROOT_DIR / "monitoring"
MONITORING_DIR.mkdir(exist_ok=True)

# PSI threshold above which a feature is flagged as significantly drifted
DRIFT_PSI_THRESHOLD: float = 0.2

# Z-score of feature mean above which a drift alert is emitted
DRIFT_ZSCORE_THRESHOLD: float = 3.0

# Number of past days included in the rolling accuracy calculation
ACCURACY_ROLLING_WINDOW: int = 5

# ── Dashboard ─────────────────────────────────────────────────────────────────

# Root directory of the browser-based dashboard
DASHBOARD_DIR      = ROOT_DIR.parent / "dashboard"

# CSV data folder the front-end reads via fetch()
DASHBOARD_DATA_DIR = DASHBOARD_DIR / "data"
DASHBOARD_DATA_DIR.mkdir(parents=True, exist_ok=True)
