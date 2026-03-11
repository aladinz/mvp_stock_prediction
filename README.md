# Stock Prediction Engine

A minimal, scalable batch pipeline for predicting next-day US equity return direction (up/down).

---

## System Overview

| Item | Detail |
|------|--------|
| **Prediction problem** | Binary classification – predict `sign(close[T+1] / close[T] − 1)` |
| **Target variable** | `1` = up day, `0` = down day |
| **Prediction horizon** | Next trading day (T+1) |
| **Universe** | Configurable list of US equities (default: 10 large-caps) |
| **Pipeline schedule** | Daily batch at 18:30 after NYSE close; weekly retraining Sunday 02:00 |

---

## Architecture Components

```
[Data Ingestion]  →  [Feature Engineering]  →  [Model Training]  →  [Prediction]  →  [Evaluation]
      ↓                       ↓                        ↓                  ↓                ↓
 yfinance / CSV        13 technical indicators    LightGBM / LR     Ranked CSV       AUC-ROC, F1
```

| Component | Module | Responsibility |
|-----------|--------|----------------|
| Data Ingestion | `src/ingestion/fetcher.py` | Download OHLCV from Yahoo Finance, cache to CSV |
| Feature Engineering | `src/features/engineer.py` | Compute returns, MAs, RSI, volatility, volume features |
| Model Training | `src/models/trainer.py` | Train LightGBM or Logistic Regression; serialise with pickle |
| Prediction | `src/models/predictor.py` | Score latest row per ticker; output confidence-ranked CSV |
| Evaluation | `src/evaluation/evaluator.py` | Accuracy, AUC-ROC, F1 over held-out test window |
| Pipeline Orchestration | `src/pipeline/runner.py` | Chain all steps for train and predict runs |
| Scheduler | `src/pipeline/scheduler.py` | `schedule`-based daily/weekly job runner |

---

## Recommended Model

**Primary – LightGBM Classifier** (`model.type: lightgbm` in config)

- Best accuracy-to-complexity trade-off for tabular financial data
- Handles feature interactions and non-linearity without preprocessing
- Built-in feature importance for interpretability and debugging
- Parameters: `n_estimators=200`, `max_depth=4`, `learning_rate=0.05`, balanced class weights

**Fallback – Logistic Regression** (used automatically if LightGBM is not installed)

- Serves as a reproducible baseline to measure added value of LightGBM
- Zero tuning required; interpretable coefficients

---

## Features Used (13 predictors)

| Group | Feature | Description |
|-------|---------|-------------|
| Momentum | `return_Nd` | Past N-day log return (N = 1, 5, 10, 20) |
| Trend | `price_maN_ratio` | `close / MA(N) − 1` (N = 10, 20, 50) |
| Oscillator | `rsi` | Wilder RSI(14) |
| Volatility | `volatility_10d`, `volatility_20d` | Rolling realised vol |
| Volume | `volume_change`, `volume_ma_ratio` | Daily change & relative to 20-day MA |
| Intraday | `high_low_range`, `close_open_return` | Range and body size |
| Calendar | `day_of_week` | Weekday encoding (0 = Mon, 4 = Fri) |

---

## Project Directory Structure

```
stock_prediction_engine/
├── config/
│   └── settings.yaml           # Universe, feature, model, and schedule config
│
├── data/                       # Auto-created at runtime (git-ignored)
│   ├── raw/                    # Cached OHLCV CSVs (one per ticker)
│   ├── processed/              # Reserved for future feature store
│   └── predictions/            # Daily prediction output CSVs
│
├── logs/                       # Execution logs + metrics.json (git-ignored)
├── models/
│   └── saved/                  # Serialised model .pkl files (git-ignored)
│
├── src/
│   ├── ingestion/
│   │   └── fetcher.py          # DataFetcher – Yahoo Finance + CSV cache
│   ├── features/
│   │   └── engineer.py         # FeatureEngineer – technical indicators
│   ├── models/
│   │   ├── trainer.py          # ModelTrainer – fit, save, load
│   │   └── predictor.py        # Predictor – score latest row, write output
│   ├── evaluation/
│   │   └── evaluator.py        # Evaluator – back-test metrics
│   └── pipeline/
│       ├── runner.py           # Pipeline – orchestrates train / predict runs
│       └── scheduler.py        # schedule-based daily/weekly job runner
│
├── tests/
│   ├── test_features.py        # Unit tests for FeatureEngineer
│   └── test_pipeline.py        # Integration tests for Trainer, Predictor, Evaluator
│
├── .gitignore
├── main.py                     # CLI entry point
├── requirements.txt
└── README.md
```

---

## Minimal Data Requirements

| Data | Source | Frequency | Min history | Notes |
|------|--------|-----------|-------------|-------|
| OHLCV prices | Yahoo Finance (`yfinance`) | Daily | 2 years | Adjusted for splits & dividends |
| Trading volume | Included in OHLCV | Daily | 2 years | Required for volume features |

- **50 trading days minimum** – enough for the longest rolling window (50-day MA)  
- **500 trading days (~2 years) recommended** for meaningful train / test splitting  
- **3 years default** (`train_start: 2022-01-01`) covering 750+ observations per ticker

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Train the model (downloads data, trains, evaluates)
python main.py train

# 3. Generate today's predictions (requires a trained model)
python main.py predict

# 4. Full run: train then predict
python main.py full

# 5. Run the scheduler (daily predictions + weekly retraining)
python -m src.pipeline.scheduler
```

### Run tests

```bash
pytest tests/ -v
```

---

## Configuration (`config/settings.yaml`)

```yaml
universe:
  tickers: ["AAPL", "MSFT", ...]    # Extend to S&P 500 for production

model:
  type: "lightgbm"                  # or "logistic_regression"
  train_start: "2022-01-01"
  train_end:   "2024-12-31"
  test_start:  "2025-01-01"

features:
  return_windows: [1, 5, 10, 20]
  ma_windows: [10, 20, 50]
  rsi_period: 14
```

---

## Extending the MVP

| Extension | Where to change |
|-----------|-----------------|
| Larger universe (S&P 500) | `config/settings.yaml` → `universe.tickers` |
| New features | `src/features/engineer.py` → `build_features()` |
| New model types | `src/models/trainer.py` → `train()` |
| Fundamental / alt data | Add `src/ingestion/fundamental_fetcher.py` |
| Portfolio construction | Add `src/portfolio/` module |
| Database storage | Replace CSV I/O with SQLite / PostgreSQL |
| Real-time predictions | Swap batch fetcher for a streaming data source |

---

## Expected Baseline Performance

On a 10-stock universe with 3 years of history and LightGBM:

| Metric | Expected range |
|--------|---------------|
| Directional accuracy | 52 – 56 % |
| AUC-ROC | 0.52 – 0.57 |
| Random baseline | 50 % / 0.50 |

> A modest but consistent edge above random is realistic for an MVP. Significant alpha
> requires richer feature sets (fundamentals, sentiment, cross-asset signals).

---

## License

MIT
