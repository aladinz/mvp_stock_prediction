# Stock Prediction Engine

A local swing-opportunity ranking dashboard with a news sentiment engine and
legacy batch direction-prediction pipelines. Rankings are experimental
decision support, not investment advice or evidence of a profitable edge.

---

## Legacy Batch Pipeline Overview

| Item | Detail |
|------|--------|
| **Prediction problem** | Binary classification – predict `sign(close[T+1] / close[T] − 1)` |
| **Target variable** | `1` = up day, `0` = down day |
| **Prediction horizon** | Next trading day (T+1) |
| **Universe** | Configurable US equities in `stock_prediction_list.txt` |
| **Pipeline schedule** | Weekday predictions at 18:30 and Sunday retraining at 02:00, in local time |

---

## Architecture Components

```
[Data Ingestion]  →  [Feature Engineering]  →  [Model Training]  →  [Prediction]  →  [Evaluation]
      ↓                       ↓                        ↓                  ↓                ↓
 yfinance / CSV        Technical indicators       LightGBM / LR     Ranked CSV       AUC-ROC, F1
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
| News Sentiment | `sentiment_engine/pipeline.py` | Score headlines, train a sentiment model, and export predictions |
| Local Dashboard | `dashboard/index.html` | Display predictions, metrics, backtests, and sentiment data from CSV files |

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

## Features Used (15 predictors with default settings)

| Group | Feature | Description |
|-------|---------|-------------|
| Momentum | `return_Nd` | Past N-day percentage return (N = 1, 5, 10, 20) |
| Trend | `price_maN_ratio` | `close / MA(N) − 1` (N = 10, 20, 50) |
| Oscillator | `rsi` | Wilder RSI(14) |
| Volatility | `volatility_10d`, `volatility_20d` | Rolling realised vol |
| Volume | `volume_change`, `volume_ma_ratio` | Daily change & relative to 20-day MA |
| Intraday | `high_low_range`, `close_open_return` | Range and body size |
| Calendar | `day_of_week` | Weekday encoding (0 = Mon, 4 = Fri) |

---

## Project Directory Structure

```
Stock_Prediction_Engine/
├── config/
│   └── settings.yaml           # Universe, feature, model, and schedule config
│
├── data/                       # Auto-created at runtime (git-ignored)
│   ├── raw/                    # Cached OHLCV CSVs (one per ticker)
│   ├── news/                   # Input headline CSVs for sentiment
│   ├── processed/              # Reserved for future feature store
│   └── predictions/            # Daily prediction output CSVs
│
├── dashboard/                  # Browser dashboard and dashboard data CSVs
├── logs/                       # Execution logs + metrics.json (git-ignored)
├── models/
│   └── saved/                  # Serialised model .pkl files (git-ignored)
├── sentiment_engine/           # News sentiment pipeline
├── shared/                     # Shared paths, logging, and validation
├── stock_prediction_engine/    # Alternative price pipeline and dashboard exports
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
├── stock_prediction_list.txt   # One ticker per line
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

Run commands from the project root. On Windows PowerShell, create and activate
a virtual environment (if you already have a working environment, activate it
instead):

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

In VS Code, select the same interpreter with **Python: Select Interpreter** and
open a new terminal. If an existing environment reports that its Python
executable cannot be found, activate a working environment or create a new one
with a different name rather than overwriting the old environment.

```powershell
# Train the model (downloads data, trains, evaluates)
python main.py train

# Generate today's predictions (requires a trained model)
python main.py predict

# Full run: train then predict
python main.py full

# Run the scheduler (weekday predictions + weekly retraining)
python -m src.pipeline.scheduler
```

The scheduler runs only while its terminal remains open. Press `Ctrl+C` to stop
it. Its schedule uses the computer's local time, not necessarily New York time.

### Open the dashboard

**Stock Direction Statistics** uses Yahoo Finance adjusted daily closes to show
historical UP/DOWN frequencies and average gains/losses for the most recent 20,
60, 90, or 120 completed trading sessions. Select a watchlist ticker or enter
any supported symbol. Each return compares a close with the previous close;
unchanged days remain in the frequency denominator. If fewer sessions are
available, the actual sample size is shown; averages with no matching days are
unavailable. The current UTC date's bar is excluded because it may be
incomplete. These historical frequencies are not future predictions.

In a separate terminal with the working environment activated, run:

```powershell
python start_dashboard.py
```

The script selects an available local port and opens the dashboard in your
browser. If the browser does not open, visit the URL printed in the terminal.
Keep the terminal open; press `Ctrl+C` to stop the server. The scheduler and
dashboard server are separate processes. If the browser reports a refused
connection, check that the server command is still running. Serve the dashboard
over HTTP rather than opening the HTML file directly so it can load its CSV data.

On Windows, a desktop shortcut can launch the dashboard directly with the
repository's virtual-environment interpreter. The shortcut's target uses
`<repo>\.venv-2\Scripts\python.exe` with `start_dashboard.py` as its argument and
the repository root as its working directory.

The interactive dashboard requires `start_dashboard.py`, not a generic static
server. It reads `stock_prediction_list.txt` and automatically ranks the
watchlist on opening or refresh. Choose a 5-, 10-, or 21-trading-day horizon
(default 5), change the sort order, or enter another Yahoo Finance ticker
without changing the saved list. Requests run one at a time; downloading
history and training can take a while. Invalid symbols, missing data, stale
benchmark dates and insufficient history are reported rather than ranked.

### Trader decision support

The action list summarizes the highest-ranked candidate, available volatility
risk, regime and sector proxy; Best Setups Tonight shows at most three ranked
watchlist names. Select a setup card to open its illustrative entry, stop,
targets and a short analysis summary in the Trade Setup section. The
highest-ranked candidate is selected after the refresh
unless a user selection or manual analysis is already active. Advanced Quant
Research is collapsed by default and retains the historical model diagnostics.
Ticker analysis, outlook, setup, score, decision, coach and local portfolio
panels group their values into responsive cards; text and controls use
high-contrast colors for readability.
Analyze Any Ticker shows the 1-, 5-, 10- and 21-session model up scores,
direction agreement and arrows comparing scores between horizons, not prices.
A score of 50% is neutral; score distance and agreement are not calibrated
confidence.
The score explainer lists each weighted component, the pre-risk subtotal,
and the ATR adjustment separately; rounding may affect displayed sums.
The regime is displayed as context and does not change the V2 score.

The optional long-side setup is an illustrative, unvalidated reference:
entry range is latest close ± 0.25 ATR14; stop is close − 1.5 ATR14;
targets are close + 1.5 ATR14 and close + 3 ATR14. Reward/risk uses the
entry midpoint, so ratios differ at other entry prices. If the stop is not
positive the setup is unavailable. The selected horizon is a reference,
not a guaranteed holding period. The most recent 20-session low and high
are support and resistance context only and do not alter the ATR levels.
Earnings risk is high at 0–7, moderate at 8–21 and low beyond 21 calendar
days from the snapshot; missing and past dates are unavailable. ATR/close is
an illustrative volatility proxy: low at 2% or less, moderate above 2% to 5%,
and high above 5%. Provider-reported earnings dates may be
unavailable, stale, or revised; independently verify them. Prices can gap,
stops may not fill at their displayed level, and the setup is not backtested,
personalized, or a recommendation.

### Institutional-style trade validation

Select a ticker and use **Institutional-Style Trade Validation** to review a
proposed long or short trade. The form preselects a sector proxy from Yahoo
metadata when possible and fills the existing illustrative long-side ATR
entry midpoint, stop and second target. These are deterministic reference
levels, not AI-generated recommendations. They are cleared when switching to
short if unchanged; enter short levels yourself. Review and adjust all levels
and proxy choices. Broad-market ETFs and unknown sectors may have no automatic
proxy.

The Yahoo VIX reading is displayed against an editable threshold, initially
22. The threshold is a user risk setting, not a value retrieved from Yahoo.
The app suggests a breakout when the latest close exceeds the prior 20-session
high, or consolidation when the last 20-session high-low range is at most
10% of the close. These simple, unvalidated hints are not pattern
verification; choose a pattern after reviewing the chart. Other patterns are
not detected automatically.

Yahoo's reported future earnings date, if available, fills the calendar-day
count from today in the single earnings selector. To override it, select
**Enter days manually**; select **Verified no upcoming earnings** only after
checking. Provider dates can be wrong or revised: verify them independently.
Missing or past dates remain unknown, not "no upcoming earnings". Confirm
catalysts and stop structure, and enter shares and account equity yourself.
A realized exit is optional. Changing a field invalidates the displayed result;
selecting another ticker clears the form.

The app automatically estimates breadth using the current dated equity
holdings of the iShares Core S&P 500 ETF (IVV) as an S&P 500 proxy and Yahoo
daily closes. It compares each available stock's close with its 50-session SMA,
aligned with SPY and the selected market snapshot. IVV holdings are a proxy,
not an official index constituent feed or total-US-market breadth; holdings
and price dates and the number of stocks covered are displayed. Holdings marked
by IVV as unlisted are excluded from the stock universe and listed in the
breadth status. At least 95%
coverage is required, and missing stocks must not be able to change the
above-50% result. Otherwise no value is filled: retry or enter a separately
verified value manually. Downloading hundreds of symbols can be slow or
rate-limited. IVV holdings more than seven calendar days older than the market
snapshot, or newer than it, are rejected.

The checklist is separate from the existing opportunity score and uses:

| Filter (maximum points) | PASS / WARN / FAIL rules |
|---|---|
| Market (20) | SPY and QQQ above 50 SMA, VIX below your threshold and breadth above 50%: 4 checks = 20; 2–3 = 10; 0–1 = 0. |
| Relative strength (15) | Stock minus SPY 21/63/126-session returns; two exceed 1%/2%/3% = 15; two below −2%/−4%/−5% = 0; otherwise 10. |
| Sector (15) | 21-session proxy return rank 1–3 and above 50 SMA = 15; rank 4–8 = 10; rank 9–12 or below SMA = 4. Below-SMA failure takes precedence. Ties share rank. |
| Trend (15) | Price vs EMA20, SMA50 and SMA200 and both SMA slopes, inverted for shorts: 4–5 checks with price beyond both SMAs = 15; 3 or more without that price gate = 9; otherwise 2. Slopes compare with the prior session. |
| Volume (10) | RVOL ≥1.2 and accumulation ≥ distribution = 10; RVOL ≥0.85 and accumulation ≥75% of distribution = 5, unless RVOL <0.85 or distribution exceeds accumulation, which fails for 0. RVOL uses the preceding 20-session average; accumulation/distribution counts higher/lower closes on higher volume in the latest 20 sessions. |
| Pattern (15) | Trader-selected High Tight Flag/Cup and Handle = 15; Bull Flag/Ascending Triangle = 14; Flat Base/Pullback to Support = 13; Breakout/Trend Continuation = 11; Consolidation = 8; unconfirmed/messy = 6. |
| Catalyst (10) | Confirmed catalysts and earnings beyond 14 days or verified no upcoming earnings = 10; 8–14 days = 5; unverified catalysts or 0–7 days = 0. Earnings within seven days are a hard blocker. |
| Stop (10) | Correct-side stop with risk/share 1–2.5 ATR14 and confirmed structure = 10; 0.75–3 ATR = 6; otherwise 0. An invalid-side or equal stop is a hard blocker. |
| Reward/risk (15) | Proposed target ≥2R = 15, ≥1.5R = 8, otherwise 0. If an exit is supplied, signed realized R ≥2 = 15, ≥1 = 10, ≥0 = 6, negative = 0; the proposed target remains required and must be on the profitable side. |
| Position sizing (10) | Stop-distance account risk ≤2% and position cost ≤25% of equity = 10; ≤3% and ≤40% = 5; otherwise 0. This does not model margin, slippage, commissions or gaps. |

Sector ranking requires all 12 same-date proxies: XLK, XLV, XLF, XLI, XLE,
XLY, XLP, XLU, XLRE, XLC, XLB and SMH. SMH is an overlapping semiconductor
industry proxy, **not** a twelfth GICS sector. The user selects the relevant
proxy. Prices must match the selected market snapshot; the latest daily bar
may be incomplete. Missing, stale or mismatched price histories are reported
instead of substituted.

Complete results show raw points out of 135, a rounded normalized 0–100
score and grade (A+ ≥95, A ≥90, B ≥80, C ≥70, D ≥60, else F); market failure
caps an A/A+ at B. Technical confluence combines market, sector, relative
strength, trend, volume, setup, stop and reward/risk (the latter scaled to
10 points) out of 110, rounded to 0–100, then subtracts 20 for market FAIL
or 8 for WARN. It is a heuristic, **not a calibrated success probability**.
The Institutional Trade Verdict summarizes these values alongside the
checklist's strongest factors, flagged risks and decision label. Input
completeness is separate; incomplete checklists remain ungraded.

The review labels are rule-based: reject for score below 65, a hard blocker,
market or catalyst FAIL, or proposed R:R below 1.5; log-open review requires
score ≥80, market and catalyst PASS, R:R ≥2 and no blocker; other complete
non-rejected cases are pending. These labels do **not** place orders or modify
the trade journal. This is not certified institutional advice. Account equity, shares and trade inputs are processed locally in memory and
not saved or sent to external data providers; Yahoo receives only public market
symbols and iShares supplies the public holdings list.

Market Health is a transparent proxy, not a breadth measure: 25 points each
for SPY, QQQ and IWM above their 50-session EMA and VIX below 20. If any
required index is unavailable or has a different date, the score is
unavailable. Index labels are bullish above, bearish below and neutral at
the EMA. VIX is low below 20, medium from 20 to below 30, and high at 30
or above. Advance/decline and market-wide breadth remain unavailable.
Sector leadership uses ETF 20-session excess return versus SPY, converted
to `clip(50 + 500 * excess_return, 0, 100)`; leading is 65 or above,
lagging 35 or below. Consumer averages XLY and XLP. These are proxies, not
sector constituent breadth; each missing or stale ETF is reported explicitly.

Coach insights are deterministic historical comparisons, not generative AI.
They compare earlier completed scored snapshots in the same horizon, regime
and score bucket; at least 20 matching outcomes are required for statistics.
Best/worst regime comparison additionally requires at least 20 observations
in each of at least two regimes within the same horizon and score bucket.
Snapshots may overlap, represent hypothetical open-to-open outcomes, and
are not independent actual trades; sample size is not statistical confidence.

Portfolio Awareness is optional and stores manually entered holdings in
`data/portfolio.json` (local and git-ignored). You can add, edit and delete
holdings; values, sector, industry and optional ETF constituent tickers are
entered manually, not synchronized with a broker. Sector and industry
exposure are proportions of manually supplied market values, with high at
40% and moderate at 20%; ETFs use their assigned category rather than an
invented constituent allocation. Duplicate tickers and manually supplied
ETF constituent overlaps are flagged without asserting their weights.
Correlations use only local `data/raw/<ticker>.csv` adjusted closes, the last
60 aligned returns, a minimum of 30 observations, and a 0.75 positive
correlation threshold. No holdings, quantities or portfolio-derived ticker
requests are sent to a market-data provider. Missing or insufficient local
data is flagged. This context does not alter trade scores, calculate position
sizes, or execute or recommend rebalancing.

### Opportunity ranking methodology

The market snapshot uses daily SPY, QQQ and VIX (`^VIX`) data on the same
date. Four equally weighted rules are SPY above its 50-day EMA, SPY above its
200-day EMA, QQQ's 20-session return above SPY's, and VIX below 20. Three or
four positive rules classify BULL, two NEUTRAL, and zero or one BEAR. Rule
agreement is the larger of the positive and negative rule counts divided by
four; it is **not statistical confidence**. It is context, not a score input.

Ticker factors require 252 valid daily observations and a latest price date
matching the market snapshot. Relative strength versus each benchmark is the
ticker's 20-session return minus the benchmark's. The average of the two is
Strong Outperformer at 10% or greater, Outperformer at 2% or greater,
Underperformer at -2% or less, and otherwise Neutral. Trend score adds 20
points for each of: close above the 20-, 50-, and 200-day EMA, volume at
least 1.2 times its prior 20-session mean, and positive relative strength
versus SPY.

The composite before risk adjustment is 40% trend, 25% relative strength,
20% selected-horizon model up score, 10% volume participation and 5%
headline sentiment. Component scores are 0–100: relative strength is
`clip(50 + 500 * average_excess_return, 0, 100)`; volume is
`clip(50 * volume_ratio, 0, 100)`; sentiment is `50 * (VADER_mean + 1)`.
The result is multiplied by
`max(0.5, 1 - max(0, ATR14 / close - 0.02) * 5)`. The score thresholds are
80 High Conviction, 65 Medium Conviction, 55 Weak Edge and otherwise No Edge.
These weights, cutoffs, labels, and the ATR penalty are **uncalibrated
heuristics**, not verified confidence, risk-adjusted returns, or evidence of
trading profitability. News unavailability leaves a ticker unranked; other
required data failures also appear explicitly. Intraday daily bars can be
incomplete, and market conditions may have changed since the displayed dates.

Each successful analysis saves a snapshot in `data/opportunity_history.sqlite3`
(local and git-ignored), including the score, regime, sentiment, sector,
exchange, model score and per-side transaction cost. On later analysis of the
same ticker, pending outcomes are settled when the exit open is available:
enter at the first exchange-session open strictly after the snapshot timestamp,
hold for the selected number of sessions, and exit at the corresponding future
open. Net return is `(exit_open / entry_open) * (1 - cost)^2 - 1`. Adjusted
opens are proxies; fills, spreads and slippage are not modeled. Settlement
currently supports Yahoo exchange codes NMS, NGM, NCM, NYQ, ASE, PCX and BTS
using the XNYS calendar; other or unknown exchanges are flagged, not guessed.
Missing prices stay unavailable. Existing snapshots without a recorded cost
are not settled using a guessed cost.

Observed metrics summarize completed **scored snapshots**, across horizons,
not independent trades or a portfolio backtest. Multiple snapshots may overlap;
the sample is dependent and selected by what was analyzed. Profit factor is
gross positive net returns divided by absolute gross negative net returns;
expected value is their arithmetic mean, win rate is the fraction above zero,
and average holding period is the mean horizon. Undefined metrics show
unavailable. Sharpe and maximum drawdown are unavailable without an explicit
portfolio/equity series. AI Coach CSV contains all snapshots and outcomes,
while the page shows the latest 100 plus sector, regime, score-group, best,
worst, and explicitly marked missed high-score snapshots, including pending
or negative outcomes. Mark a
snapshot entered, missed, or undecided in the history table; no action is
inferred from a hypothetical result. Score-group win rates are empirical,
not confidence calibration; true calibration requires a probability target.
Historical point-in-time news was not collected, so no historical composite
strategy backtest is claimed.

In Advanced Quant Research, the Next-Day Predictions table and its CSV export use those current watchlist
forecasts, not the older batch predictions. The listed date is the latest
available price-data date; the target is the following trading close, which
may already have passed if the data is stale. Holdout accuracy belongs to the
same ticker-specific one-day model. The score distance is the scaled distance
of the up score from 50%, not calibrated confidence. Failed tickers are reported instead of
silently showing old predictions.

The interactive forecasts train a separate ticker-specific model for 1, 5, 10
and 21 trading days using up to five years of daily price history. Each predicts
whether the closing price at that horizon exceeds the latest available close.
The displayed up score is the model's probability estimate, not a predicted
price return or a calibrated guarantee. A chronological holdout reports
historical directional accuracy; training labels that overlap the holdout
are excluded. The final model is refit on all available labelled history.
Overlapping holdout periods are not independent, and past accuracy does not
guarantee future results. The latest daily bar may be incomplete while markets
are open. Forecasts are not financial advice.

Every successful interactive forecast saves one historical holdout evaluation
per ticker and horizon in `data/interactive_evaluations.sqlite3` (local and
git-ignored). The dashboard's Evaluation History displays these records with
their model type, training sample count, price-data date, holdout feature-date range, last observed outcome date,
sample count, accuracy, precision, recall, F1 and AUC-ROC. Precision, recall
and F1 use the up class; undefined metrics are shown as unavailable. Filter by
ticker and horizon or page through older runs. These are evaluations of the
pre-refit holdout model, not the realized accuracy of future forecasts; each
refresh can add another run. Existing batch-model evaluations remain separate.
Headline tone scores are not price forecasts and have no directional evaluation.
The historical batch table orders valid ISO dates newest first and flags
invalid dates without changing the saved records. Its accuracy chart plots
up to 20 valid dated records on a 0–100% scale, with a 50% reference line;
records with invalid dates or accuracy values are excluded and counted.

The advanced selected-ticker model performance and legacy backtest cards update whenever the
selected forecast is calculated. The first successful watchlist forecast is
selected by default; click another watchlist tile or forecast any ticker to
change it. Both cards show the actual calculation time in local time and the
price-data or simulation dates separately. Refresh clears previous card
results while new forecasts run. Failures are shown rather than replaced with
old CSV values.

The performance card shows the one-day model's chronological holdout metrics.
The backtest uses the same fixed pre-holdout model's one-day predictions; it is
not the performance of the final refitted model or a walk-forward retraining.
After the feature-date close, the long/cash signal is executed at the next
observed open and held until the following open. The model's prediction target
is close-to-close, so simulated open-to-open returns are a different measure.
Missing signals hold cash, the final position is closed, and each position
change costs `BACKTEST_TRANSACTION_COST` (currently 0.1% one-way), with no
slippage. Adjusted historical opens are a proxy for executable prices; fills at
the exact open are not guaranteed. Buy-and-hold excludes fees. Annualisation
uses the configured trading-day count (252 by default) and the Sharpe ratio uses annualised mean
daily return, daily volatility and the configured risk-free rate. Win rate is
the share of all simulated days with positive net returns, including cash days.
The final holdout signal cannot be tested until the following open is available.
This is a hypothetical simulation, not investment advice or a guarantee.

The older batch CSV predictions shown below the interactive panel are separate:
they are filtered to the saved watchlist and labelled with their export date.
Changing the list does not regenerate them; `python main.py predict` or the
scheduler does that. Historical batch evaluations and the historical
sentiment-model table likewise show their own saved exports and may be stale.
The old backtest CSV is not used by the selected-ticker backtest card.
Interactive forecasts do not modify those CSV files or the saved ticker list.

Training exports evaluation metrics to `dashboard/data/metrics.csv`, and
prediction exports price predictions to `dashboard/data/predictions.csv`.
The dashboard also reads ticker win-rate and sentiment CSVs from
`dashboard/data/`; these require their corresponding data-producing workflows
and may not be updated by the main price pipeline.

### News sentiment

The dashboard automatically fetches up to 25 Yahoo Finance headlines per
watchlist ticker, keeping only timestamped headlines from the previous seven
calendar days. Enter any supported ticker in the news panel (or the forecast
form) to check it without editing the watchlist. Click a news tile to see the
latest publication time and headline count. The mean VADER compound score
describes headline tone, not a directional forecast or probability; Yahoo's
feed can contain indirectly related articles. Missing or unavailable news is
reported rather than replaced with old results. Sentiment trend compares the
mean of the most recent 3.5 days with the preceding 3.5 days; it is unavailable
unless both periods contain headlines. Refresh repeats the lookup.

The separate historical one-day sentiment-model table displays saved CSV
predictions for the current watchlist. Its reported target date is a calendar
day estimate, not a trading calendar. It does not use the recent Yahoo news
lookup or automatically train a multi-horizon sentiment model.

Put headline CSV files in `data/news/` with at least `date`, `ticker`, and
`headline` columns. Sentiment training also requires price data in `data/raw/`;
configure its date ranges in `sentiment_engine/config.py`. Train the sentiment
model separately:

```powershell
python -c "from sentiment_engine.pipeline import SentimentPipeline; SentimentPipeline().train()"
```

`python main.py predict` and `python main.py full` also attempt sentiment
prediction when the sentiment engine is available. If news or a trained
sentiment model is unavailable, sentiment results may be empty or skipped.

### Run tests

```bash
pytest tests/ -v
```

---

## Configuration (`config/settings.yaml`)

`stock_prediction_list.txt` takes precedence over the YAML ticker list when it
contains entries. Edit that file to change the universe; blank lines and lines
starting with `#` are ignored. If it is absent or empty, the YAML list is used.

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
| Larger universe (S&P 500) | `stock_prediction_list.txt` (or `config/settings.yaml` if the file is absent or empty) |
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
