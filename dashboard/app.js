/**
 * Stock Prediction Engine – Dashboard JavaScript
 * ================================================
 * Loads CSV data from ./data/ via fetch(), parses it, and renders:
 *   - Summary metric cards
 *   - Equity curve line chart (Canvas 2D)
 *   - Predictions table with sort / filter / search
 *   - Model performance metrics grid
 *   - Accuracy history bar chart (Canvas 2D)
 *   - Backtest stat list
 *   - Win-rate semi-gauge (Canvas 2D)
 *   - Evaluation history table
 *
 * No external dependencies. Uses the native Canvas 2D API for charts.
 *
 * Quick start
 * -----------
 * Serve the dashboard/ folder with any static file server:
 *   python -m http.server 8080   (then open http://localhost:8080)
 *   npx serve .
 */

/* ── CSV paths ──────────────────────────────────────────────────────────── */
const DATA = {
  predictions:         "./data/predictions.csv",
  metrics:             "./data/metrics.csv",
  backtest:            "./data/backtest.csv",
  equity:              "./data/equity_curve.csv",
  tickerWinrate:       "./data/ticker_winrate.csv",
  sentimentPredictions:"./data/sentiment_predictions.csv",
  sentimentSnapshot:   "./data/sentiment_feature_snapshot.csv",
  sentimentMetrics:    "./data/sentiment_metrics.csv",
};

/* ── Application state ──────────────────────────────────────────────────── */
const state = {
  predictions: [],
  metrics:     [],
  backtest:    [],
  equity:      [],
  tickerWinrate: {},  // { TICKER: { win_rate, wins, total_trades } }
  predsFiltered: [], // after search/filter
  sentimentPredictions: [],   // all rows from sentiment_predictions.csv
  sentimentByTicker:    {},   // latest row per ticker { TICKER: row }
  sentimentSnapshot:    {},   // latest feature snapshot per ticker
  sortCol:  "confidence",
  sortDir:  "desc",
};

let forecastQueue = Promise.resolve();
let watchlistRun = null;
let watchlistRefreshRequested = false;
let watchlistTickers = null;
let sentimentQueue = Promise.resolve();
let sentimentWatchlistRun = null;
let recentSentiment = {};
let evaluationOffset = 0;
let evaluationFilters = { ticker: "", horizon: "" };
let evaluationRequest = 0;
const evaluationPageSize = 50;

async function loadEvaluationHistory() {
  const requestId = ++evaluationRequest;
  const status = document.getElementById("evaluationStatus");
  const body = document.getElementById("interactiveMetricsBody");
  const prev = document.getElementById("evaluationPrev");
  const next = document.getElementById("evaluationNext");
  status.textContent = "Loading evaluation history…";
  prev.disabled = true;
  next.disabled = true;
  try {
    const query = new URLSearchParams({ ...evaluationFilters, offset: String(evaluationOffset) });
    const response = await fetch("./api/evaluations?" + query, { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `History request failed (${response.status}).`);
    if (requestId !== evaluationRequest) return;
    const metric = (value, percent = false) => value === null
      ? "–" : percent ? `${(value * 100).toFixed(1)}%` : value.toFixed(3);
    body.innerHTML = data.rows.length ? data.rows.map(row => `<tr>
      <td class="mono">${esc(new Date(row.recorded_at).toLocaleString())}</td>
      <td>${esc(row.ticker)}</td><td>${row.horizon} trading days</td>
      <td>${esc(row.model)}</td><td class="mono">${row.training_samples}</td>
      <td class="mono">${esc(row.as_of)}</td>
      <td class="mono">${esc(row.holdout_start)} to ${esc(row.holdout_end)}</td>
      <td class="mono">${esc(row.outcome_end)}</td>
      <td class="mono">${metric(row.accuracy, true)}</td>
      <td class="mono">${metric(row.precision, true)}</td>
      <td class="mono">${metric(row.recall, true)}</td>
      <td class="mono">${metric(row.f1)}</td><td class="mono">${metric(row.auc_roc)}</td>
      <td class="mono">${row.samples}</td></tr>`).join("")
      : `<tr><td colspan="14" class="table__empty">No evaluations for these filters yet. Run a forecast to record them.</td></tr>`;
    status.textContent = data.rows.length
      ? `Showing ${evaluationOffset + 1}–${evaluationOffset + data.rows.length}${data.has_more ? " (more available)" : ""}. Times are local.`
      : "No matching evaluations.";
    prev.disabled = evaluationOffset === 0;
    next.disabled = !data.has_more;
  } catch (error) {
    if (requestId !== evaluationRequest) return;
    body.innerHTML = `<tr><td colspan="14" class="table__empty">Evaluation history unavailable.</td></tr>`;
    status.textContent = `Could not load evaluation history: ${error.message}`;
    prev.disabled = evaluationOffset === 0;
  }
}

document.getElementById("evaluationFilter").addEventListener("submit", event => {
  event.preventDefault();
  evaluationFilters = {
    ticker: document.getElementById("evaluationTicker").value.trim().toUpperCase(),
    horizon: document.getElementById("evaluationHorizon").value,
  };
  evaluationOffset = 0;
  loadEvaluationHistory();
});
document.getElementById("evaluationPrev").addEventListener("click", () => {
  evaluationOffset = Math.max(0, evaluationOffset - evaluationPageSize);
  loadEvaluationHistory();
});
document.getElementById("evaluationNext").addEventListener("click", () => {
  evaluationOffset += evaluationPageSize;
  loadEvaluationHistory();
});

function requestSentiment(ticker) {
  const task = sentimentQueue.then(async () => {
    const response = await fetch("./api/sentiment", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `News request failed (${response.status}).`);
    return data;
  });
  sentimentQueue = task.catch(() => {});
  return task;
}

function formatNewsTime(iso) {
  return new Date(iso).toLocaleString();
}

function describeSentiment(data) {
  return `${data.ticker}: ${data.sentiment} tone (${data.score.toFixed(3)}, ` +
    `${data.headline_count} headlines in ${data.window_days} calendar days). ` +
    `Latest published ${formatNewsTime(data.latest_published)} (local time).`;
}

async function lookupSentiment(ticker) {
  const result = document.getElementById("sentimentResult");
  result.textContent = `Checking news for ${ticker}…`;
  try {
    result.textContent = describeSentiment(await requestSentiment(ticker));
  } catch (error) {
    result.textContent = `Could not check news for ${ticker}: ${error.message}`;
  }
}

document.getElementById("sentimentForm").addEventListener("submit", async event => {
  event.preventDefault();
  const ticker = document.getElementById("sentimentTicker").value.trim().toUpperCase();
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  try {
    await lookupSentiment(ticker);
  } finally {
    button.disabled = false;
  }
});

async function updateSentimentWatchlist(tickers) {
  if (sentimentWatchlistRun) {
    await sentimentWatchlistRun;
    return updateSentimentWatchlist(tickers);
  }
  sentimentWatchlistRun = (async () => {
    recentSentiment = {};
    renderSentimentHeatmap();
    const status = document.getElementById("sentimentStatus");
    const failed = [];
    for (let i = 0; i < tickers.length; i++) {
      const ticker = tickers[i];
      status.textContent = `Checking news for ${ticker} (${i + 1}/${tickers.length})…`;
      try {
        recentSentiment[ticker] = { data: await requestSentiment(ticker) };
      } catch (error) {
        recentSentiment[ticker] = { error: error.message };
        failed.push(`${ticker}: ${error.message}`);
      }
      renderSentimentHeatmap();
    }
    status.textContent = failed.length
      ? `News check finished with errors: ${failed.join("; ")}`
      : "Watchlist news checked. Select a ticker for details.";
  })();
  try {
    await sentimentWatchlistRun;
  } finally {
    sentimentWatchlistRun = null;
  }
}

function requestForecast(ticker) {
  const task = forecastQueue.then(async () => {
    const response = await fetch("./api/forecast", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Forecast failed (${response.status}).`);
    loadEvaluationHistory();
    return data;
  });
  forecastQueue = task.catch(() => {});
  return task;
}

function renderForecast(data) {
  const rows = data.forecasts.map(f =>
    `<tr><td>${f.trading_days} trading day${f.trading_days === 1 ? "" : "s"}</td>` +
    `<td>${(f.prob_up * 100).toFixed(1)}% up</td>` +
    `<td>${(f.holdout_accuracy * 100).toFixed(1)}% (${f.holdout_samples} observations)</td></tr>`
  ).join("");
  document.getElementById("forecastResult").innerHTML =
    `<strong>${esc(data.ticker)}</strong> · latest price date ${esc(data.as_of)}` +
    `<div class="table-wrap"><table class="table"><thead><tr>` +
    `<th>Horizon</th><th>Model score</th><th>Chronological holdout accuracy</th>` +
    `</tr></thead><tbody>${rows}</tbody></table></div>`;
}

document.getElementById("forecastForm").addEventListener("submit", async event => {
  event.preventDefault();
  const ticker = document.getElementById("forecastTicker").value.trim().toUpperCase();
  const result = document.getElementById("forecastResult");
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  result.textContent = `Calculating ${ticker}…`;
  lookupSentiment(ticker);
  try {
    renderForecast(await requestForecast(ticker));
  } catch (error) {
    result.textContent = `Could not forecast ${ticker}: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});

async function updateWatchlist() {
  if (watchlistRun) {
    watchlistRefreshRequested = true;
    return watchlistRun;
  }
  watchlistRun = (async () => {
    const status = document.getElementById("watchlistStatus");
    const grid = document.getElementById("watchlistGrid");
    grid.innerHTML = "";
    try {
      const response = await fetch("./api/watchlist", { cache: "no-store" });
      if (!response.ok) throw new Error(`Watchlist request failed (${response.status}).`);
      const data = await response.json();
      watchlistTickers = data.tickers;
      renderHeatmap();
      renderSummaryCards();
      renderSentimentTable();
      updateSentimentWatchlist(watchlistTickers);
      const failed = [];
      for (let i = 0; i < watchlistTickers.length; i++) {
        const ticker = watchlistTickers[i];
        status.textContent = `Calculating ${ticker} (${i + 1}/${watchlistTickers.length})…`;
        try {
          const forecast = await requestForecast(ticker);
          const next = forecast.forecasts[0];
          const isUp = next.prob_up >= 0.5;
          const tile = document.createElement("button");
          tile.type = "button";
          tile.className = `heat-tile heat-tile--${isUp ? "up" : "down"}`;
          tile.title = "Show all forecast horizons";
          tile.innerHTML = `<div class="heat-tile__ticker">${esc(forecast.ticker)}</div>` +
            `<div class="heat-tile__arrow">${isUp ? "▲" : "▼"}</div>` +
            `<div class="heat-tile__prob">${(next.prob_up * 100).toFixed(1)}% up</div>` +
            `<div class="heat-tile__sig">Data: ${esc(forecast.as_of)}</div>`;
          tile.addEventListener("click", () => renderForecast(forecast));
          grid.appendChild(tile);
        } catch (error) {
          failed.push(`${ticker}: ${error.message}`);
        }
      }
      status.textContent = failed.length
        ? `Watchlist finished with errors: ${failed.join("; ")}`
        : "Watchlist forecasts updated. Select a ticker to see all horizons.";
    } catch (error) {
      watchlistTickers = null;
      status.textContent = `Watchlist unavailable: ${error.message}. Start the dashboard with python start_dashboard.py.`;
      document.getElementById("sentimentStatus").textContent = `Watchlist unavailable: ${error.message}.`;
    }
    renderHeatmap();
    renderSummaryCards();
    renderSentimentHeatmap();
    renderSentimentTable();
  })();
  try {
    await watchlistRun;
  } finally {
    watchlistRun = null;
    if (watchlistRefreshRequested) {
      watchlistRefreshRequested = false;
      updateWatchlist();
    }
  }
}

/* ============================================================================
   CSV PARSER
   Handles quoted fields, trims whitespace, returns [{col:val}, …]
   ============================================================================ */

function parseCSV(text) {
  const lines = text.trim().split("\n");
  if (lines.length < 1) return [];

  const headers = splitCSVRow(lines[0]);
  if (headers.length === 0) return [];

  const rows = [];
  for (let i = 1; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) continue;
    const values = splitCSVRow(line);
    const row = {};
    headers.forEach((h, idx) => { row[h.trim()] = (values[idx] || "").trim(); });
    rows.push(row);
  }
  return rows;
}

function splitCSVRow(line) {
  const result = [];
  let cur = "", inQuotes = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (ch === '"') {
      inQuotes = !inQuotes;
    } else if (ch === "," && !inQuotes) {
      result.push(cur);
      cur = "";
    } else {
      cur += ch;
    }
  }
  result.push(cur);
  return result;
}

/* ============================================================================
   DATA LOADING
   ============================================================================ */

async function fetchCSV(url) {
  try {
    const res = await fetch(url + "?t=" + Date.now()); // bust cache
    if (!res.ok) return [];
    const text = await res.text();
    return parseCSV(text);
  } catch {
    return [];
  }
}

async function loadAll() {
  showToast("Refreshing data…", "info");

  const [predictions, metrics, backtest, equity, tickerWinrate,
         sentimentPredictions, sentimentSnapshot] = await Promise.all([
    fetchCSV(DATA.predictions),
    fetchCSV(DATA.metrics),
    fetchCSV(DATA.backtest),
    fetchCSV(DATA.equity),
    fetchCSV(DATA.tickerWinrate),
    fetchCSV(DATA.sentimentPredictions),
    fetchCSV(DATA.sentimentSnapshot),
  ]);

  state.predictions = predictions;
  state.metrics     = metrics;
  state.backtest    = backtest;
  state.equity      = equity;

  // Index win-rate rows by ticker for O(1) lookup
  state.tickerWinrate = {};
  tickerWinrate.forEach(r => {
    if (r.ticker) state.tickerWinrate[r.ticker.trim().toUpperCase()] = r;
  });

  // Sentiment predictions – keep all rows; also index latest per ticker
  state.sentimentPredictions = sentimentPredictions;
  state.sentimentByTicker = {};
  // Sort by date ascending so last entry per ticker is the most recent
  const sortedSent = [...sentimentPredictions].sort((a, b) =>
    String(a.date).localeCompare(String(b.date))
  );
  sortedSent.forEach(r => {
    if (r.ticker) state.sentimentByTicker[r.ticker.trim().toUpperCase()] = r;
  });

  // Sentiment feature snapshot
  state.sentimentSnapshot = {};
  sentimentSnapshot.forEach(r => {
    if (r.ticker) state.sentimentSnapshot[r.ticker.trim().toUpperCase()] = r;
  });

  // Sort predictions by confidence descending by default
  state.predictions.sort((a, b) => toNum(b.confidence) - toNum(a.confidence));
  state.predsFiltered = [...state.predictions];

  renderAll();
  updateTimestamp();
  showToast("Data loaded", "success");
}

/* ============================================================================
   RENDER ORCHESTRATOR
   ============================================================================ */

function renderAll() {
  renderSummaryCards();
  renderHeatmap();
  renderSentimentHeatmap();
  renderEquityChart();
  renderPredictionsTable();
  renderSentimentTable();
  renderMetricsGrid();
  renderAccuracyChart();
  renderBacktestStats();
  renderGauge();
  renderMetricsTable();
}

/* ============================================================================
   SUMMARY CARDS
   Five headline KPIs derived from the latest records in each dataset.
   ============================================================================ */

function renderSummaryCards() {
  const container = document.getElementById("summaryCards");
  const pred  = state.predictions;
  const met   = state.metrics.length  ? state.metrics[state.metrics.length - 1]  : null;
  const back  = state.backtest.length ? state.backtest[state.backtest.length - 1] : null;

  // KPI 1 – Tickers covered
  const nTickers = pred.length;
  const nUp      = pred.filter(r => r.direction === "up").length;
  const pctUp    = nTickers ? Math.round((nUp / nTickers) * 100) : 0;

  // KPI 2 – Model accuracy
  const accuracy = met ? pct(met.accuracy) : "–";
  const accClass = met ? qualityClass(toNum(met.accuracy), 0.55, 0.5) : "";

  // KPI 3 – AUC-ROC
  const auc = met ? toNum(met.auc_roc).toFixed(3) : "–";

  // KPI 4 – Sharpe ratio
  const sharpe = back ? toNum(back.sharpe_ratio).toFixed(2) : "–";

  // KPI 5 – Max drawdown
  const mdd = back ? pct(back.max_drawdown, true) : "–";

  // KPI 5 – Sentiment bullish ratio
  const sentRows = (watchlistTickers || [])
    .map(ticker => state.sentimentByTicker[ticker.toUpperCase()])
    .filter(Boolean);
  const sentBull = sentRows.filter(r => (r.signal || "").toLowerCase().includes("buy")).length;
  const sentPct  = sentRows.length ? Math.round((sentBull / sentRows.length) * 100) : null;
  const sentCard = {
    label: "Historical Sentiment Model",
    value: sentPct !== null ? sentPct + "%" : "–",
    sub:   sentRows.length
      ? `${sentBull}/${sentRows.length} saved watchlist signals were buy`
      : "No saved sentiment-model data",
    cls:   sentPct !== null && sentPct >= 50 ? "card--accent-up" : sentPct !== null ? "card--accent-down" : "",
    stripe: sentPct !== null && sentPct >= 50 ? "card--stripe-green" : sentPct !== null ? "card--stripe-red" : "card--stripe-yellow",
    icon:  "🗞️",
  };

  const cards = [
    {
      label: "Saved Batch Tickers",
      value: nTickers || "–",
      sub:   nTickers ? `${pctUp}% up in saved export` : "No prediction data",
      cls:   nTickers && pctUp >= 50 ? "card--accent-up" : "",
      stripe: "card--stripe-blue",
      icon:  "📊",
    },
    {
      label: "Batch Model Accuracy",
      value: accuracy,
      sub:   met ? `${met.date || "Unknown date"} · ${met.n_samples || "?"} test samples` : "No metrics available",
      cls:   accClass ? `card--accent-${accClass === "good" ? "up" : accClass === "bad" ? "down" : ""}` : "",
      stripe: accClass === "good" ? "card--stripe-green" : accClass === "bad" ? "card--stripe-red" : "card--stripe-yellow",
      icon:  "🎯",
    },
    {
      label: "Batch AUC-ROC",
      value: auc,
      sub:   met ? `Held-out test set · ${met.date || "unknown date"}` : "No metrics available",
      cls:   "card--accent-blue",
      stripe: "card--stripe-blue",
      icon:  "📐",
    },
    {
      label: "Sharpe Ratio",
      value: sharpe,
      sub:   "Annualised, risk-free 5%",
      cls:   back && toNum(back.sharpe_ratio) > 1 ? "card--accent-up"
           : back && toNum(back.sharpe_ratio) < 0 ? "card--accent-down" : "",
      stripe: back && toNum(back.sharpe_ratio) > 1 ? "card--stripe-green"
            : back && toNum(back.sharpe_ratio) < 0 ? "card--stripe-red" : "card--stripe-yellow",
      icon:  "⚡",
    },
    {
      label: "Max Drawdown",
      value: mdd,
      sub:   "Peak-to-trough",
      cls:   "card--accent-down",
      stripe: "card--stripe-red",
      icon:  "📉",
    },
    sentCard,
  ];

  container.innerHTML = cards.map(c => `
    <div class="card ${c.stripe} ${c.cls}">
      <span class="card__icon">${c.icon}</span>
      <div class="card__label">${c.label}</div>
      <div class="card__value">${c.value}</div>
      <div class="card__sub">${c.sub}</div>
    </div>
  `).join("");

  // Animate numeric card values
  container.querySelectorAll(".card__value").forEach(el => {
    const raw = el.textContent.trim();
    const n = parseFloat(raw.replace(/[^0-9.\-]/g, ""));
    if (!isNaN(n) && raw !== "–" && !raw.includes("e")) {
      animateCounter(el, raw, 700);
    }
  });
}

/* ============================================================================
   EQUITY CURVE CHART
   Draws a smooth line chart on the canvas using native Canvas 2D API.
   ============================================================================ */

function renderEquityChart() {
  const canvas   = document.getElementById("equityChart");
  const empty    = document.getElementById("equityEmpty");
  const badge    = document.getElementById("equityBadge");
  const equity   = state.equity;

  if (!equity.length || !equity[0].strategy) {
    canvas.classList.add("hidden");
    empty.classList.remove("hidden");
    return;
  }

  canvas.classList.remove("hidden");
  empty.classList.add("hidden");

  const strat = equity.map(r => toNum(r.strategy));
  const bench = equity.map(r => toNum(r.benchmark));
  const labels = equity.map(r => r.date);

  const finalRet = strat.length ? ((strat[strat.length - 1] - 1) * 100).toFixed(1) : "0";
  badge.textContent = `${parseFloat(finalRet) > 0 ? "+" : ""}${finalRet}% return`;
  badge.className   = `panel__badge badge ${parseFloat(finalRet) >= 0 ? "badge--up" : "badge--down"}`;

  drawLineChart(canvas, [
    { data: strat, color: "#4f8ef7", fill: "rgba(79,142,247,0.08)", label: "Strategy" },
    { data: bench, color: "#fbbf24", fill: null,                    label: "Buy & Hold", dash: [5,3] },
  ], labels);
}

/* ============================================================================
   PREDICTIONS TABLE
   Sortable, filterable, searchable.
   ============================================================================ */

function renderPredictionsTable() {
  applyPredFilters();
  renderPredRows();
  document.getElementById("predCount").textContent =
    state.predictions.length ? `${state.predictions.length} tickers` : "No data";
}

function applyPredFilters() {
  const search = document.getElementById("searchInput").value.trim().toLowerCase();
  const dir    = document.getElementById("dirFilter").value;
  const conf   = document.getElementById("confFilter").value;

  state.predsFiltered = state.predictions.filter(row => {
    if (search && !row.ticker?.toLowerCase().includes(search)) return false;
    if (dir && row.direction !== dir) return false;
    if (conf) {
      const c = toNum(row.confidence);
      if (conf === "high"   && c <= 0.5)         return false;
      if (conf === "medium" && (c < 0.25 || c > 0.5)) return false;
      if (conf === "low"    && c >= 0.25)         return false;
    }
    return true;
  });

  // Re-sort
  const { sortCol, sortDir } = state;
  state.predsFiltered.sort((a, b) => {
    const av = a[sortCol] || "", bv = b[sortCol] || "";
    const an = toNum(av), bn = toNum(bv);
    const cmp = isNaN(an) || isNaN(bn)
      ? av.localeCompare(bv)
      : an - bn;
    return sortDir === "asc" ? cmp : -cmp;
  });
}

function renderPredRows() {
  const tbody   = document.getElementById("predsBody");
  const showing = document.getElementById("predsShowing");
  const rows    = state.predsFiltered;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="table__empty">No predictions match your filters.</td></tr>`;
    showing.textContent = "";
    return;
  }

  tbody.innerHTML = rows.map(r => {
    const isUp  = r.direction === "up";
    const pUp   = toNum(r.prob_up);
    const conf  = toNum(r.confidence);
    const confPct = Math.round(conf * 100);
    const sig   = signalLabel(r);
    const days  = daysUntil(r.pred_date);
    const wr    = state.tickerWinrate[(r.ticker || "").toUpperCase()];
    const wrVal = wr ? toNum(wr.win_rate) : NaN;
    const wrCls = isNaN(wrVal) ? "" : wrVal >= 0.6 ? "prob-up" : wrVal < 0.5 ? "prob-down" : "";
    const wrTip = wr ? `${wr.wins}/${wr.total_trades} correct since ${wr.test_start}` : "";

    return `
      <tr>
        <td><span class="ticker-chip">${esc(r.ticker || "–")}</span></td>
        <td class="mono">${esc(r.date || "–")}</td>
        <td class="mono">${esc(r.pred_date || "–")}${days ? `<span class="days-badge ${days.cls}">${days.text}</span>` : ""}</td>
        <td>
          <span class="pill pill--${isUp ? "up" : "down"}">
            ${isUp ? "▲ Up" : "▼ Down"}
          </span>
        </td>
        <td><span class="sig-label ${sig.cls}">${sig.label}</span></td>
        <td>
          <span class="${pUp >= 0.5 ? "prob-up" : "prob-down"}">
            ${isNaN(pUp) ? "–" : (pUp * 100).toFixed(1) + "%"}
          </span>
        </td>
        <td>
          <span class="${wrCls}" title="${wrTip}">
            ${isNaN(wrVal) ? "–" : (wrVal * 100).toFixed(1) + "%"}
          </span>
        </td>
        <td>
          <div class="conf-bar-wrap">
            <div class="conf-bar">
              <div class="conf-bar__fill" style="width:${confPct}%"></div>
            </div>
            <span class="conf-val">${isNaN(conf) ? "–" : confPct + "%"}</span>
          </div>
        </td>
      </tr>`;
  }).join("");

  showing.textContent = `Showing ${rows.length} of ${state.predictions.length} predictions`;
}

/* ── Sort header click ──────────────────────────────────────────────────── */
document.querySelectorAll("#predsTable th.sortable").forEach(th => {
  th.addEventListener("click", () => {
    const col = th.dataset.col;
    if (state.sortCol === col) {
      state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
    } else {
      state.sortCol = col;
      state.sortDir = "asc";
    }
    // Update header classes
    document.querySelectorAll("#predsTable th.sortable").forEach(h => {
      h.classList.remove("sort-asc", "sort-desc");
    });
    th.classList.add(state.sortDir === "asc" ? "sort-asc" : "sort-desc");
    renderPredRows();
  });
});

/* ── Filter / search listeners ──────────────────────────────────────────── */
["searchInput", "dirFilter", "confFilter"].forEach(id => {
  document.getElementById(id).addEventListener("input", () => {
    applyPredFilters();
    renderPredRows();
  });
});

/* ============================================================================
   METRICS GRID  – latest evaluation run
   ============================================================================ */

function renderMetricsGrid() {
  const grid  = document.getElementById("metricsGrid");
  const badge = document.getElementById("metricsBadge");
  const met   = state.metrics.length ? state.metrics[state.metrics.length - 1] : null;

  if (!met) {
    grid.innerHTML = `<div class="metric-item" style="grid-column:1/-1">
      <div class="metric-item__label">No metrics available</div>
    </div>`;
    badge.textContent = "";
    return;
  }

  badge.textContent = met.date ? `Last run: ${met.date}` : "";

  const items = [
    { label: "Accuracy",  val: pct(met.accuracy),  cls: qualityClass(toNum(met.accuracy), 0.56, 0.51) },
    { label: "Precision", val: pct(met.precision),  cls: qualityClass(toNum(met.precision), 0.56, 0.51) },
    { label: "Recall",    val: pct(met.recall),     cls: qualityClass(toNum(met.recall), 0.56, 0.51) },
    { label: "F1 Score",  val: toNum(met.f1).toFixed(3),  cls: qualityClass(toNum(met.f1), 0.56, 0.51) },
    { label: "AUC-ROC",   val: toNum(met.auc_roc).toFixed(3), cls: qualityClass(toNum(met.auc_roc), 0.6, 0.55) },
  ];

  grid.innerHTML = items.map(item => `
    <div class="metric-item">
      <div class="metric-item__label">${item.label}</div>
      <div class="metric-item__value ${item.cls}">${item.val}</div>
    </div>
  `).join("");
}

/* ============================================================================
   ACCURACY HISTORY BAR CHART
   ============================================================================ */

function renderAccuracyChart() {
  const canvas = document.getElementById("accuracyChart");
  const empty  = document.getElementById("accuracyEmpty");
  const rows   = state.metrics.slice(-20); // last 20 runs

  if (!rows.length) {
    canvas.classList.add("hidden");
    empty.classList.remove("hidden");
    return;
  }

  canvas.classList.remove("hidden");
  empty.classList.add("hidden");

  const data   = rows.map(r => toNum(r.accuracy));
  const labels = rows.map(r => r.date ? r.date.slice(5) : ""); // MM-DD

  drawBarChart(canvas, data, labels, "#4f8ef7", 0.5);
}

/* ============================================================================
   BACKTEST STAT LIST
   ============================================================================ */

function renderBacktestStats() {
  const list  = document.getElementById("backtestStats");
  const badge = document.getElementById("backtestBadge");
  const back  = state.backtest.length ? state.backtest[state.backtest.length - 1] : null;

  if (!back) {
    list.innerHTML = `<li class="stat-list__empty">No backtest data available yet.</li>`;
    badge.textContent = "";
    return;
  }

  badge.textContent = back.date ? `Last run: ${back.date}` : "";

  const cumRet  = toNum(back.cumulative_return);
  const annRet  = toNum(back.annualised_return);
  const mdd     = toNum(back.max_drawdown);
  const bh      = toNum(back.benchmark_return);

  const items = [
    { key: "Cumulative Return",    val: pct(back.cumulative_return), pos: cumRet >= 0 },
    { key: "vs Buy & Hold",        val: back.benchmark_return ? pct(back.benchmark_return) : "–", pos: bh >= 0 },
    { key: "Annualised Return",    val: pct(back.annualised_return), pos: annRet >= 0 },
    { key: "Annualised Volatility",val: pct(back.annualised_vol) },
    { key: "Sharpe Ratio",         val: toNum(back.sharpe_ratio).toFixed(2), pos: toNum(back.sharpe_ratio) >= 0 },
    { key: "Max Drawdown",         val: pct(back.max_drawdown, true), pos: false, negative: true },
    { key: "Win Rate",             val: pct(back.win_rate), pos: toNum(back.win_rate) >= 0.5 },
    { key: "Total Trades",         val: back.total_trades || "–" },
    { key: "Days Simulated",       val: back.n_days || "–" },
  ];

  list.innerHTML = items.map(item => `
    <li class="stat-list__item">
      <span class="stat-list__key">${item.key}</span>
      <span class="stat-list__val ${item.negative ? "neg" : item.pos === true ? "pos" : item.pos === false ? "neg" : ""}">
        ${item.val}
      </span>
    </li>
  `).join("");
}

/* ============================================================================
   WIN-RATE SEMI-GAUGE
   Draws a half-donut arc gauge using Canvas 2D arcs.
   ============================================================================ */

function renderGauge() {
  const canvas = document.getElementById("gaugeChart");
  const label  = document.getElementById("gaugeLabel");
  const back   = state.backtest.length ? state.backtest[state.backtest.length - 1] : null;

  const winRate = back ? toNum(back.win_rate) : 0;
  label.textContent = back ? `Win rate: ${pct(back.win_rate)}` : "";

  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const cx = W / 2, cy = H - 12, r = H - 22;
  const startAngle = Math.PI, endAngle = 2 * Math.PI;

  // Track
  ctx.beginPath();
  ctx.arc(cx, cy, r, startAngle, endAngle);
  ctx.lineWidth = 14;
  ctx.strokeStyle = "rgba(255,255,255,0.06)";
  ctx.lineCap = "round";
  ctx.stroke();

  // Fill
  const fillAngle = startAngle + Math.PI * winRate;
  const fillColor = winRate >= 0.55 ? "#2dd4a0"
                  : winRate >= 0.45 ? "#f5c842"
                  : "#f06b6b";

  ctx.beginPath();
  ctx.arc(cx, cy, r, startAngle, fillAngle);
  ctx.lineWidth = 14;
  ctx.strokeStyle = fillColor;
  ctx.stroke();

  // Center text
  ctx.fillStyle = "#e8eaf2";
  ctx.font = `bold ${Math.round(H * 0.28)}px -apple-system, sans-serif`;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(back ? `${Math.round(winRate * 100)}%` : "–", cx, cy - r * 0.3);
}

/* ============================================================================
   EVALUATION HISTORY TABLE
   ============================================================================ */

function renderMetricsTable() {
  const tbody = document.getElementById("metricsBody");
  const rows  = [...state.metrics].reverse(); // latest first

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="table__empty">No evaluation history yet. Run the pipeline to generate metrics.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map(r => {
    const acc = toNum(r.accuracy), auc = toNum(r.auc_roc);
    return `
      <tr>
        <td class="mono">${esc(r.date || "–")}</td>
        <td class="mono" ${colorAttr(acc, 0.56, 0.51)}>${isNaN(acc) ? "–" : pct(r.accuracy)}</td>
        <td class="mono" ${colorAttr(toNum(r.precision), 0.56, 0.51)}>${isNaN(toNum(r.precision)) ? "–" : pct(r.precision)}</td>
        <td class="mono" ${colorAttr(toNum(r.recall), 0.56, 0.51)}>${isNaN(toNum(r.recall)) ? "–" : pct(r.recall)}</td>
        <td class="mono" ${colorAttr(toNum(r.f1), 0.56, 0.51)}>${isNaN(toNum(r.f1)) ? "–" : toNum(r.f1).toFixed(3)}</td>
        <td class="mono" ${colorAttr(auc, 0.6, 0.55)}>${isNaN(auc) ? "–" : auc.toFixed(3)}</td>
        <td class="mono">${esc(r.n_samples || "–")}</td>
      </tr>`;
  }).join("");
}

/* ============================================================================
   CANVAS CHART HELPERS
   Pure Canvas 2D – no external libraries.
   ============================================================================ */

/**
 * drawLineChart(canvas, series, labels)
 * series: [{data:[], color, fill, label, dash?}]
 * labels: string[] (x-axis labels)
 */
function drawLineChart(canvas, series, labels) {
  const DPR = window.devicePixelRatio || 1;
  // Size canvas to its CSS layout size × DPR for sharpness
  const rect = canvas.getBoundingClientRect();
  canvas.width  = rect.width  * DPR;
  canvas.height = rect.height * DPR;
  const ctx = canvas.getContext("2d");
  ctx.scale(DPR, DPR);

  const W = rect.width, H = rect.height;
  const PAD_L = 50, PAD_R = 20, PAD_T = 16, PAD_B = 36;
  const chartW = W - PAD_L - PAD_R;
  const chartH = H - PAD_T - PAD_B;

  ctx.clearRect(0, 0, W, H);

  // Compute global min/max across all series
  const allVals = series.flatMap(s => s.data);
  const minV = Math.min(...allVals), maxV = Math.max(...allVals);
  const range = maxV - minV || 1;

  const xPos = i => PAD_L + (i / Math.max(labels.length - 1, 1)) * chartW;
  const yPos = v => PAD_T + chartH - ((v - minV) / range) * chartH;

  // Grid lines
  ctx.strokeStyle = "rgba(255,255,255,0.05)";
  ctx.lineWidth = 1;
  for (let g = 0; g <= 4; g++) {
    const y = PAD_T + (g / 4) * chartH;
    ctx.beginPath(); ctx.moveTo(PAD_L, y); ctx.lineTo(PAD_L + chartW, y); ctx.stroke();
    // Y-axis label
    const val = maxV - (g / 4) * range;
    ctx.fillStyle = "rgba(139,147,168,0.7)";
    ctx.font = `10px var(--font, sans-serif)`;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(val.toFixed(2) + "x", PAD_L - 6, y);
  }

  // X-axis labels (evenly spaced, up to 8 labels)
  const step = Math.ceil(labels.length / 8);
  ctx.fillStyle = "rgba(139,147,168,0.6)";
  ctx.font = "10px sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (let i = 0; i < labels.length; i += step) {
    const xx = xPos(i);
    ctx.fillText(labels[i] ? labels[i].slice(5) : "", xx, PAD_T + chartH + 6);
  }

  // Draw each series
  series.forEach(({ data, color, fill, dash }) => {
    if (!data.length) return;

    // Optional fill under curve
    if (fill) {
      ctx.beginPath();
      ctx.moveTo(xPos(0), yPos(data[0]));
      data.forEach((v, i) => ctx.lineTo(xPos(i), yPos(v)));
      ctx.lineTo(xPos(data.length - 1), PAD_T + chartH);
      ctx.lineTo(xPos(0), PAD_T + chartH);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
    }

    // Line
    ctx.beginPath();
    ctx.setLineDash(dash || []);
    ctx.lineWidth = 2;
    ctx.strokeStyle = color;
    ctx.lineJoin = "round";
    ctx.moveTo(xPos(0), yPos(data[0]));
    data.forEach((v, i) => ctx.lineTo(xPos(i), yPos(v)));
    ctx.stroke();
    ctx.setLineDash([]);
  });

  // Baseline (y = 1.0) reference line
  if (minV < 1.0 && maxV > 1.0) {
    const y0 = yPos(1.0);
    ctx.beginPath();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.lineWidth = 1;
    ctx.moveTo(PAD_L, y0);
    ctx.lineTo(PAD_L + chartW, y0);
    ctx.stroke();
    ctx.setLineDash([]);
  }
}

/**
 * drawBarChart(canvas, data, labels, color, baseline)
 */
function drawBarChart(canvas, data, labels, color, baseline = 0) {
  const DPR = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  canvas.width  = rect.width  * DPR;
  canvas.height = rect.height * DPR;
  const ctx = canvas.getContext("2d");
  ctx.scale(DPR, DPR);

  const W = rect.width, H = rect.height;
  const PAD_L = 42, PAD_R = 10, PAD_T = 10, PAD_B = 28;
  const chartW = W - PAD_L - PAD_R;
  const chartH = H - PAD_T - PAD_B;

  ctx.clearRect(0, 0, W, H);

  const minV = Math.min(baseline - 0.05, ...data);
  const maxV = Math.max(baseline + 0.05, ...data);
  const range = maxV - minV || 1;
  const yPos = v => PAD_T + chartH - ((v - minV) / range) * chartH;

  const n = data.length;
  const barW = Math.max(2, (chartW / n) - 3);

  // Grid
  ctx.strokeStyle = "rgba(255,255,255,0.05)";
  ctx.lineWidth = 1;
  [0, 0.25, 0.5, 0.75, 1].forEach(t => {
    const y = PAD_T + (1 - t) * chartH;
    ctx.beginPath(); ctx.moveTo(PAD_L, y); ctx.lineTo(PAD_L + chartW, y); ctx.stroke();
    const val = minV + t * range;
    ctx.fillStyle = "rgba(139,147,168,0.6)";
    ctx.font = "10px sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText((val * 100).toFixed(0) + "%", PAD_L - 4, y);
  });

  // Bars
  data.forEach((v, i) => {
    const x   = PAD_L + i * (chartW / n) + ((chartW / n) - barW) / 2;
    const y0  = yPos(baseline);
    const y1  = yPos(v);
    const top = Math.min(y0, y1), h = Math.abs(y0 - y1) || 1;
    ctx.fillStyle = v >= baseline ? color : "#f87171";
    ctx.beginPath();
    roundRect(ctx, x, top, barW, h, 3);
    ctx.fill();
  });

  // Baseline line
  const yBase = yPos(baseline);
  ctx.beginPath();
  ctx.setLineDash([4, 3]);
  ctx.strokeStyle = "rgba(255,255,255,0.18)";
  ctx.lineWidth = 1;
  ctx.moveTo(PAD_L, yBase); ctx.lineTo(PAD_L + chartW, yBase);
  ctx.stroke();
  ctx.setLineDash([]);

  // X labels
  ctx.fillStyle = "rgba(139,147,168,0.6)";
  ctx.font = "9px sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  const labelStep = Math.ceil(n / 6);
  for (let i = 0; i < n; i += labelStep) {
    const x = PAD_L + i * (chartW / n) + (chartW / n) / 2;
    ctx.fillText(labels[i] || "", x, PAD_T + chartH + 5);
  }
}

/** roundRect path helper (for older browsers without native roundRect) */
function roundRect(ctx, x, y, w, h, r) {
  r = Math.min(r, w / 2, h / 2);
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

/* ============================================================================
   UTILITY FUNCTIONS
   ============================================================================ */

/**
 * Animate a numeric card value from 0 to its target.
 * Preserves the original format (%, decimal places, suffix).
 */
function animateCounter(el, targetStr, duration) {
  const suffix   = targetStr.replace(/[\d.\-]/g, "");         // e.g. "%" or "x"
  const target   = parseFloat(targetStr.replace(/[^0-9.\-]/g, ""));
  const decimals = (targetStr.split(".")[1] || "").replace(/[^0-9]/g, "").length;

  if (isNaN(target)) return;

  const start = performance.now();
  function step(now) {
    const elapsed = now - start;
    const progress = Math.min(elapsed / duration, 1);
    // Ease-out cubic
    const eased = 1 - Math.pow(1 - progress, 3);
    const current = target * eased;
    el.textContent = current.toFixed(decimals) + suffix;
    if (progress < 1) requestAnimationFrame(step);
    else el.textContent = targetStr; // snap to exact value
  }
  requestAnimationFrame(step);
}

/** Parse a string/number to float safely. */
function toNum(v) { return parseFloat(String(v)); }

/* ============================================================================
   SIGNAL STRENGTH
   Derives an actionable label from direction + prob_up + confidence.
   ============================================================================ */
function signalLabel(row) {
  const dir  = row.direction;
  const prob = toNum(row.prob_up);
  const conf = toNum(row.confidence);
  if (dir === "up") {
    if (prob >= 0.65 && conf >= 0.35) return { label: "Strong Buy",  cls: "sig--strong-buy"  };
    if (prob >= 0.55)                 return { label: "Buy",         cls: "sig--buy"         };
    return                                   { label: "Watch",       cls: "sig--watch"       };
  }
  if (dir === "down") {
    if (prob <= 0.38 && conf >= 0.3)  return { label: "Strong Sell", cls: "sig--strong-sell" };
    if (prob <= 0.46)                 return { label: "Sell",        cls: "sig--sell"        };
    return                                   { label: "Watch",       cls: "sig--watch"       };
  }
  return { label: "Watch", cls: "sig--watch" };
}

/* ============================================================================
   DAYS UNTIL TARGET DATE
   ============================================================================ */
function daysUntil(dateStr) {
  if (!dateStr) return null;
  const today  = new Date(); today.setHours(0, 0, 0, 0);
  // Parse as local date (not UTC) to avoid timezone off-by-one
  const parts  = String(dateStr).split("-").map(Number);
  if (parts.length < 3) return null;
  const target = new Date(parts[0], parts[1] - 1, parts[2]);
  if (isNaN(target.getTime())) return null;
  const diff = Math.round((target - today) / 86400000);
  if (diff === 0)  return { text: "Today",    cls: "days-badge--today" };
  if (diff === 1)  return { text: "Tomorrow", cls: "days-badge--today" };
  if (diff < 0)    return { text: `${Math.abs(diff)}d ago`, cls: "days-badge--past" };
  return               { text: `In ${diff}d`, cls: "" };
}

/* ============================================================================
   CONVICTION HEATMAP
   One tile per ticker — green=Up, red=Down, brightness tracks confidence.
   ============================================================================ */
function renderHeatmap() {
  const grid = document.getElementById("heatmapGrid");
  if (!grid) return;
  const allowed = watchlistTickers && new Set(watchlistTickers.map(t => t.toUpperCase()));
  const rows = allowed
    ? state.predictions.filter(r => allowed.has((r.ticker || "").toUpperCase()))
    : [];
  const missing = allowed
    ? watchlistTickers.filter(t => !rows.some(r => (r.ticker || "").toUpperCase() === t.toUpperCase()))
    : [];
  const dates = rows.map(r => r.date).filter(Boolean).sort();
  document.getElementById("exportStatus").textContent =
    `Saved export date: ${dates.length ? dates[dates.length - 1] : "none"}. ` +
    (allowed ? `Filtered to the current watchlist.${missing.length ? ` Missing from export: ${missing.join(", ")}.` : ""}`
      : "Watchlist not loaded; saved predictions are hidden.");
  if (!rows.length) {
    grid.innerHTML = `<span style="color:var(--text-muted);font-size:13px;padding:8px 0">No prediction data</span>`;
    return;
  }
  grid.innerHTML = rows.map(r => {
    const isUp = r.direction === "up";
    const prob = toNum(r.prob_up);
    // Show the dominant probability — prob of the predicted direction
    const displayProb = isUp ? prob : (1 - prob);
    const sig  = signalLabel(r);
    const wr   = state.tickerWinrate[(r.ticker || "").toUpperCase()];
    const wrVal = wr ? toNum(wr.win_rate) : NaN;
    const wrStr = isNaN(wrVal) ? "" : (wrVal * 100).toFixed(0) + "% WR";
    // Sentiment overlay
    const savedSent = state.sentimentByTicker[(r.ticker || "").toUpperCase()];
    const sent = savedSent && savedSent.date && r.date &&
      String(savedSent.date).slice(0, 10) === String(r.date).slice(0, 10) ? savedSent : null;
    const sentStr  = (sent && sent.signal) ? String(sent.signal).trim() : "";
    const sentLow  = sentStr.toLowerCase();
    const sentIsBuy  = sentLow.includes("buy");
    const sentIsSell = sentLow.includes("sell");
    // Explicit agree/disagree — no JS object-truthiness shortcuts
    const modelsAgree    = sentStr.length > 0 && ((isUp && sentIsBuy)  || (!isUp && sentIsSell));
    const modelsDisagree = sentStr.length > 0 && ((isUp && sentIsSell) || (!isUp && sentIsBuy));
    if (sentStr) console.log(`[badge] ${r.ticker} | price=${r.direction} isUp=${isUp} | sent="${sentStr}" isBuy=${sentIsBuy} isSell=${sentIsSell} | agree=${modelsAgree} disagree=${modelsDisagree}`);
    const sentIcon = sentStr
      ? (modelsAgree
          ? `<span class="heat-tile__sent heat-tile__sent--agree">📰 ${esc(sentStr)}</span>`
          : modelsDisagree
            ? `<span class="heat-tile__sent heat-tile__sent--disagree">📰 ${esc(sentStr)}</span>`
            : `<span class="heat-tile__sent">📰 ${esc(sentStr)}</span>`)
      : "";
    return `<div class="heat-tile heat-tile--${isUp ? "up" : "down"}${modelsAgree ? " heat-tile--confirm" : ""}" title="Saved export: ${esc(r.date || "unknown date")} · Prob Up: ${isNaN(prob) ? "–" : (prob * 100).toFixed(0)}%${wrStr ? " · " + wrStr : ""}${sentStr ? " · Historical sentiment model: " + esc(sentStr) : ""}">
      <div class="heat-tile__ticker">${esc(r.ticker || "–")}</div>
      <div class="heat-tile__arrow">${isUp ? "▲" : "▼"}</div>
      <div class="heat-tile__prob-label">${isUp ? "PROB UP" : "PROB DOWN"}</div>
      <div class="heat-tile__prob">${isNaN(displayProb) ? "–" : (displayProb * 100).toFixed(0) + "%"}</div>
      <div class="heat-tile__sig">${sig.label}${wrStr ? " · " + wrStr : ""}</div>
      ${sentIcon}
    </div>`;
  }).join("");
}

/* ============================================================================
   SENTIMENT ENGINE – HEATMAP
   One tile per ticker showing the latest sentiment signal.
   ============================================================================ */
function renderSentimentHeatmap() {
  const grid = document.getElementById("sentimentHeatGrid");
  if (!grid) return;
  grid.innerHTML = "";
  if (!watchlistTickers) {
    grid.textContent = "Watchlist not loaded.";
    return;
  }
  watchlistTickers.forEach(ticker => {
    const entry = recentSentiment[ticker];
    const data = entry && entry.data;
    const direction = !data ? "neutral" : data.sentiment === "positive" ? "up" :
      data.sentiment === "negative" ? "down" : "neutral";
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = `heat-tile heat-tile--${direction} sent-tile`;
    tile.title = data ? describeSentiment(data) : entry ? entry.error : "Waiting for news";
    tile.innerHTML = `<div class="heat-tile__ticker">${esc(ticker)}</div>` +
      `<div class="heat-tile__arrow">📰</div>` +
      `<div class="heat-tile__prob">${data ? data.score.toFixed(3) : "–"}</div>` +
      `<div class="heat-tile__sig">${data ? esc(data.sentiment) : entry ? "Unavailable" : "Waiting"}</div>` +
      `<div class="heat-tile__sig">${data ? `${data.headline_count} headlines` : ""}</div>`;
    if (data) tile.addEventListener("click", () => {
      document.getElementById("sentimentResult").textContent = describeSentiment(data);
    });
    grid.appendChild(tile);
  });
}

/* ============================================================================
   SENTIMENT ENGINE – PREDICTIONS TABLE
   Full history table from sentiment_predictions.csv, latest date on top.
   ============================================================================ */
function renderSentimentTable() {
  const tbody = document.getElementById("sentimentBody");
  if (!tbody) return;
  const badge = document.getElementById("sentimentCount");

  // Only show rows for tickers present in the current price-model universe
  const activeTickers = new Set((watchlistTickers || []).map(t => t.toUpperCase()));
  const rows = [...state.sentimentPredictions]
    .filter(r => activeTickers.has((r.ticker || "").toUpperCase()))
    .sort((a, b) => String(b.date).localeCompare(String(a.date)));

  // Tickers in active universe with no sentiment rows at all
  const tickersWithData = new Set(rows.map(r => (r.ticker || "").toUpperCase()));
  const missingTickers  = [...activeTickers].filter(t => !tickersWithData.has(t)).sort();

  if (!rows.length && !missingTickers.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="table__empty">Watchlist not loaded or no saved sentiment-model predictions.</td></tr>`;
    if (badge) badge.textContent = "No data";
    return;
  }

  if (badge) badge.textContent = `${rows.length} saved prediction${rows.length !== 1 ? "s" : ""}`;

  const noDataRows = missingTickers.map(t => `<tr>
    <td><span class="ticker-chip">${esc(t)}</span></td>
    <td class="mono" colspan="7" style="color:var(--text-muted);font-style:italic">No saved one-day model prediction for this ticker.</td>
  </tr>`).join("");

  tbody.innerHTML = rows.map(r => {
    const signal = r.signal || "Watch";
    const prob   = toNum(r.prob_up);
    const conf   = toNum(r.confidence);
    const isUp   = (r.direction || "").toUpperCase() === "UP";
    const isBuy  = signal.toLowerCase().includes("buy");
    const isSell = signal.toLowerCase().includes("sell");
    const sigCls = isBuy   ? "sig--strong-buy"
                 : isSell  ? "sig--strong-sell" : "sig--watch";
    const days   = daysUntil(r.pred_date);
    // Snap feature values from snapshot
    const snap   = state.sentimentSnapshot[(r.ticker || "").toUpperCase()];
    const vader  = snap ? toNum(snap.vader_mean) : NaN;
    const confPct = Math.round(conf * 100);
    return `<tr>
      <td><span class="ticker-chip">${esc(r.ticker || "–")}</span></td>
      <td class="mono">${esc(r.date || "–")}</td>
      <td class="mono">${esc(r.pred_date || "–")}${days ? `<span class="days-badge ${days.cls}">${days.text}</span>` : ""}</td>
      <td><span class="pill pill--${isUp ? "up" : "down"}">${isUp ? "▲ Up" : "▼ Down"}</span></td>
      <td><span class="sig-label ${sigCls}">${esc(signal)}</span></td>
      <td class="${isUp ? "prob-up" : "prob-down"}">${isNaN(prob) ? "–" : (prob*100).toFixed(1)+"%"}</td>
      <td>
        <span class="${isNaN(vader) ? "" : vader >= 0 ? "prob-up" : "prob-down"}">
          ${isNaN(vader) ? "–" : vader.toFixed(3)}
        </span>
      </td>
      <td>
        <div class="conf-bar-wrap">
          <div class="conf-bar"><div class="conf-bar__fill" style="width:${confPct}%"></div></div>
          <span class="conf-val">${isNaN(conf) ? "–" : confPct+"%"}</span>
        </div>
      </td>
    </tr>`;
  }).join("") + noDataRows;
}

/* ============================================================================
   EXPORT PREDICTIONS CSV
   ============================================================================ */
function exportPredictionsCSV() {
  const rows = state.predsFiltered;
  if (!rows.length) { showToast("No data to export", "error"); return; }
  const headers = ["Ticker", "Date", "Pred Date", "Signal", "Direction", "Prob Up %", "Ticker Win Rate %", "Confidence %"];
  const lines   = [headers.join(",")];
  rows.forEach(r => {
    const sig = signalLabel(r);
    const wr  = state.tickerWinrate[(r.ticker || "").toUpperCase()];
    const wrVal = wr ? (toNum(wr.win_rate) * 100).toFixed(1) : "";
    lines.push([
      r.ticker, r.date, r.pred_date, sig.label, r.direction,
      isNaN(toNum(r.prob_up))    ? "" : (toNum(r.prob_up)    * 100).toFixed(1),
      wrVal,
      isNaN(toNum(r.confidence)) ? "" : (toNum(r.confidence) * 100).toFixed(0),
    ].join(","));
  });
  const blob = new Blob([lines.join("\n")], { type: "text/csv" });
  const url  = URL.createObjectURL(blob);
  const a    = Object.assign(document.createElement("a"), {
    href: url,
    download: `predictions_${new Date().toISOString().slice(0, 10)}.csv`,
  });
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  showToast("Predictions exported ✓", "success");
}

/** Format as percentage string. negSign forces a minus sign for negative values. */
function pct(v, forceSign = false) {
  const n = toNum(v);
  if (isNaN(n)) return "–";
  const s = (n * 100).toFixed(1) + "%";
  return forceSign && n < 0 ? s : s;
}

/** Return a CSS class name based on thresholds. */
function qualityClass(v, goodThreshold, warnThreshold) {
  if (isNaN(v)) return "";
  if (v >= goodThreshold) return "good";
  if (v >= warnThreshold) return "warn";
  return "bad";
}

/** Return data- attribute string for table cell colouring. */
function colorAttr(v, good, warn) {
  if (isNaN(v)) return "";
  if (v >= good) return `data-good="true"`;
  if (v >= warn) return `data-warn="true"`;
  return `data-bad="true"`;
}

/** Escape HTML to prevent XSS when inserting CSV values. */
function esc(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** Show a brief toast notification. */
let _toastTimer;
function showToast(msg, type = "info") {
  const el = document.getElementById("toast");
  clearTimeout(_toastTimer);
  el.textContent = msg;
  el.className   = `toast toast--${type}`;
  _toastTimer = setTimeout(() => { el.className = "toast hidden"; }, 2800);
}

/** Update the "last updated" timestamp in the nav. */
function updateTimestamp() {
  const el = document.getElementById("lastUpdated");
  const now = new Date();
  el.textContent = "Updated " + now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

/* ============================================================================
   RESPONSIVE CHART RESIZE
   Redraw charts when the window is resized.
   ============================================================================ */
let _resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(_resizeTimer);
  _resizeTimer = setTimeout(() => {
    renderEquityChart();
    renderAccuracyChart();
    renderGauge();
  }, 150);
});

/* ============================================================================
   REFRESH BUTTON
   ============================================================================ */
document.getElementById("refreshBtn").addEventListener("click", () => {
  loadAll();
  updateWatchlist();
  loadEvaluationHistory();
});
document.getElementById("exportBtn").addEventListener("click", exportPredictionsCSV);

/* ============================================================================
   BOOT
   ============================================================================ */
loadAll();
updateWatchlist();
loadEvaluationHistory();
