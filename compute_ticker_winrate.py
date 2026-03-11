"""
compute_ticker_winrate.py
=========================
Computes per-ticker historical win rate by running the saved model over
each ticker's test period (2025-01-01 onward) and comparing predictions
to actual next-day price direction.

Output: dashboard/data/ticker_winrate.csv
  ticker, win_rate, total_trades, wins, test_start

Run from project root:
  python compute_ticker_winrate.py
"""

import csv
import pickle
from pathlib import Path

import pandas as pd
import yaml

from src.features.engineer import FeatureEngineer

# ── Config ────────────────────────────────────────────────────────────────
with open("config/settings.yaml") as fh:
    cfg = yaml.safe_load(fh)

TEST_START   = cfg["model"]["test_start"]
RAW_PATH     = Path(cfg["data"]["raw_path"])
MODEL_PATH   = Path(cfg["model"]["model_path"]) / "model.pkl"
OUT_PATH     = Path("dashboard/data/ticker_winrate.csv")
TICKERS      = cfg["universe"]["tickers"]

engineer     = FeatureEngineer(cfg["features"])
FEATURE_COLS = engineer.get_feature_columns()

# ── Load saved model ──────────────────────────────────────────────────────
if not MODEL_PATH.exists():
    raise FileNotFoundError(f"Model not found: {MODEL_PATH}. Run training first.")

with open(MODEL_PATH, "rb") as fh:
    model = pickle.load(fh)

# ── Compute per-ticker win rate ───────────────────────────────────────────
results = []

for ticker in TICKERS:
    raw_file = RAW_PATH / f"{ticker}.csv"
    if not raw_file.exists():
        print(f"  SKIP {ticker}: raw data not found")
        continue

    raw  = pd.read_csv(raw_file, index_col="date", parse_dates=True).sort_index()
    feat = engineer.build_features(raw)

    test = feat.loc[TEST_START:].copy()
    if test.empty:
        print(f"  SKIP {ticker}: no test data after {TEST_START}")
        continue

    X      = test[FEATURE_COLS]
    y      = test["target"]
    y_pred = model.predict(X)

    wins  = int((y_pred == y.values).sum())
    total = len(y)
    rate  = wins / total if total > 0 else 0.0

    results.append({
        "ticker":       ticker,
        "win_rate":     round(rate, 4),
        "wins":         wins,
        "total_trades": total,
        "test_start":   TEST_START,
    })
    print(f"  {ticker}: {wins}/{total} = {rate:.1%}")

# ── Write CSV ─────────────────────────────────────────────────────────────
OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
with open(OUT_PATH, "w", newline="") as fh:
    writer = csv.DictWriter(fh, fieldnames=["ticker", "win_rate", "wins", "total_trades", "test_start"])
    writer.writeheader()
    writer.writerows(results)

print(f"\nSaved → {OUT_PATH}")
