# Stock Prediction Engine

Minimal, production-style batch pipeline for predicting next-day US equity return direction (up / down) using LightGBM.

---

## Module Overview

| File | Responsibility |
|------|---------------|
| `config.py` | Single source of truth – tickers, dates, feature windows, model params, paths |
| `data_loader.py` | `DataLoader` – download OHLCV from Yahoo Finance; optional CSV cache |
| `feature_engineering.py` | `add_features()` – returns, momentum, MAs, volatility, volume, intraday |
| `dataset_builder.py` | `DatasetBuilder` – attach target, remove leakage, time-split |
| `train_model.py` | `train()` / `save_model()` / `load_model()` – LightGBM + joblib |
| `predict.py` | `Predictor.predict_latest()` – score most recent row per ticker |
| `evaluate.py` | `evaluate()` / `print_report()` / `save_metrics()` – sklearn metrics |
| `pipeline.py` | `run()` – orchestrates all stages end-to-end |

---

## Features Engineered (14 predictors)

| Group | Column(s) |
|-------|-----------|
| Daily return | `daily_return` |
| Momentum | `mom_5d`, `mom_10d` |
| Moving averages | `ma_10`, `ma_20`, `ma_50` |
| Price vs MA | `price_vs_ma_10`, `price_vs_ma_20`, `price_vs_ma_50` |
| Volatility | `volatility_20d` |
| Volume | `volume_change`, `volume_vs_ma` |
| Intraday | `high_low_range`, `close_open_ret` |

---

## Quick Start

```bash
# Install dependencies (from workspace root with venv active)
pip install -r stock_prediction_engine/requirements.txt

# Run the full pipeline (ingest → features → train → evaluate → predict)
python -m stock_prediction_engine.pipeline

# Skip retraining and only run prediction with an existing model
python -m stock_prediction_engine.pipeline --skip-train

# Run on a custom ticker list
python -m stock_prediction_engine.pipeline --tickers AAPL MSFT NVDA

# Individual stages
python -m stock_prediction_engine.train_model
python -m stock_prediction_engine.predict
python -m stock_prediction_engine.evaluate
```

---

## Data Flow

```
[config.py]           – universe, windows, model params
     │
     ▼
[data_loader.py]      – yfinance OHLCV download → dict[ticker, DataFrame]
     │
     ▼
[feature_engineering.py] – add_features() → DataFrame with indicator columns
     │
     ▼
[dataset_builder.py]  – attach target (next-day direction), time-split, no leakage
     │
     ├──► [train_model.py]  – LGBMClassifier.fit() → saved .joblib artifact
     │
     ├──► [evaluate.py]     – accuracy, AUC-ROC, F1 on held-out test set
     │
     └──► [predict.py]      – score latest row → confidence-ranked predictions CSV
```

---

## Configuration (`config.py`)

```python
TICKERS         = ["AAPL", "MSFT", ...]   # extend to S&P 500 for production
TRAIN_START     = "2022-01-01"
TRAIN_END       = "2024-12-31"
TEST_START      = "2025-01-01"

MOMENTUM_WINDOWS  = [5, 10]
MA_WINDOWS        = [10, 20, 50]
VOLATILITY_WINDOW = 20
```

---

## Prediction Output

`Predictor.predict_latest()` returns a DataFrame sorted by confidence:

```
 ticker        date   pred_date  prob_up direction  confidence
   NVDA  2026-03-10  2026-03-11   0.6312        up      0.2624
   AAPL  2026-03-10  2026-03-11   0.5887        up      0.1774
   MSFT  2026-03-10  2026-03-11   0.4203      down      0.1594
    ...
```

---

## Expected Baseline Performance

| Metric | Typical range |
|--------|--------------|
| Directional accuracy | 52 – 56 % |
| AUC-ROC | 0.52 – 0.58 |
| Random baseline | 50 % / 0.50 |

---

## Extending the Engine

| Extension | Where |
|-----------|-------|
| Add features | `feature_engineering.py` → `add_features()` |
| New model type | `train_model.py` → `train()` |
| Larger universe | `config.py` → `TICKERS` |
| Fundamental / alt data | New `fundamental_loader.py` module |
| Portfolio construction | New `portfolio.py` module |
| Production scheduling | `src/pipeline/scheduler.py` (see top-level package) |
