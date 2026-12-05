/**
 * Stock Prediction Engine – Dashboard JavaScript
 * ================================================
 * Loads CSV data from ./data/ via fetch(), parses it, and renders:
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
  tickerWinrate:       "./data/ticker_winrate.csv",
  sentimentPredictions:"./data/sentiment_predictions.csv",
  sentimentSnapshot:   "./data/sentiment_feature_snapshot.csv",
  sentimentMetrics:    "./data/sentiment_metrics.csv",
};

/* ── Application state ──────────────────────────────────────────────────── */
const state = {
  predictions: [],
  watchlistPredictions: [],
  metrics:     [],
  selectedForecast: null,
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
let watchlistErrors = {};
let selectedTicker = null;
let cardsMessage = "Waiting for a current forecast.";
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
  selectCardForecast(data);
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

function selectCardForecast(forecast) {
  selectedTicker = forecast.ticker;
  state.selectedForecast = forecast;
  renderMetricsGrid();
  renderBacktestStats();
  renderGauge();
}

function clearCardForecast(message) {
  state.selectedForecast = null;
  cardsMessage = message;
  renderMetricsGrid();
  renderBacktestStats();
  renderGauge();
}

function updateWatchlistForecast(forecast) {
  if (!watchlistTickers || !watchlistTickers.includes(forecast.ticker)) return;
  const next = forecast.forecasts.find(f => f.trading_days === 1);
  if (!next) throw new Error(`No one-day forecast returned for ${forecast.ticker}.`);
  const row = {
    ticker: forecast.ticker,
    date: forecast.as_of,
    direction: next.prob_up >= 0.5 ? "up" : "down",
    prob_up: next.prob_up,
    confidence: Math.abs(next.prob_up - 0.5) * 2,
    holdout_accuracy: next.holdout_accuracy,
    holdout_samples: next.holdout_samples,
    forecast,
  };
  state.watchlistPredictions = state.watchlistPredictions.filter(r => r.ticker !== row.ticker);
  state.watchlistPredictions.push(row);
  const hadError = Object.hasOwn(watchlistErrors, row.ticker);
  delete watchlistErrors[row.ticker];
  renderWatchlistForecasts();
  renderPredictionsTable();
  if (!selectedTicker || selectedTicker === forecast.ticker) selectCardForecast(forecast);
  if (hadError && !watchlistRun) showWatchlistResult();
}

function renderWatchlistForecasts() {
  const grid = document.getElementById("watchlistGrid");
  grid.innerHTML = "";
  for (const ticker of watchlistTickers || []) {
    const row = state.watchlistPredictions.find(r => r.ticker === ticker);
    if (!row) continue;
    const isUp = row.direction === "up";
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = `heat-tile heat-tile--${isUp ? "up" : "down"}`;
    tile.title = "Show all forecast horizons";
    tile.innerHTML = `<div class="heat-tile__ticker">${esc(row.ticker)}</div>` +
      `<div class="heat-tile__arrow">${isUp ? "▲" : "▼"}</div>` +
      `<div class="heat-tile__prob">${(row.prob_up * 100).toFixed(1)}% up</div>` +
      `<div class="heat-tile__sig">Data: ${esc(row.date)}</div>`;
    tile.addEventListener("click", () => renderForecast(row.forecast));
    grid.appendChild(tile);
  }
}

function setWatchlistStatus(message) {
  document.getElementById("watchlistStatus").textContent = message;
  document.getElementById("predsStatus").textContent = message;
}

function showWatchlistResult() {
  const failed = Object.entries(watchlistErrors).map(([ticker, error]) => `${ticker}: ${error}`);
  if (!state.selectedForecast && !selectedTicker) {
    clearCardForecast(failed.length
      ? `No current forecast available. ${failed.join("; ")}`
      : "No watchlist forecasts available.");
  }
  setWatchlistStatus(failed.length
    ? `Watchlist finished with errors: ${failed.join("; ")}`
    : "Watchlist forecasts updated. Select a ticker to see all horizons.");
}

document.getElementById("forecastForm").addEventListener("submit", async event => {
  event.preventDefault();
  const ticker = document.getElementById("forecastTicker").value.trim().toUpperCase();
  const result = document.getElementById("forecastResult");
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  result.textContent = `Calculating ${ticker}…`;
  if (selectedTicker === ticker) clearCardForecast(`Calculating ${ticker}…`);
  lookupSentiment(ticker);
  try {
    const forecast = await requestForecast(ticker);
    updateWatchlistForecast(forecast);
    renderForecast(forecast);
  } catch (error) {
    result.textContent = `Could not forecast ${ticker}: ${error.message}`;
    if (selectedTicker === ticker) clearCardForecast(result.textContent);
  } finally {
    button.disabled = false;
  }
});

async function updateWatchlist() {
  if (watchlistRun) {
    watchlistRefreshRequested = true;
    watchlistTickers = null;
    state.watchlistPredictions = [];
    clearCardForecast("Refresh queued; waiting for the current request.");
    renderWatchlistForecasts();
    renderPredictionsTable();
    setWatchlistStatus("Refresh queued; waiting for the current request…");
    return watchlistRun;
  }
  watchlistRun = (async () => {
    watchlistTickers = null;
    state.watchlistPredictions = [];
    watchlistErrors = {};
    clearCardForecast("Calculating current watchlist forecasts.");
    renderWatchlistForecasts();
    renderPredictionsTable();
    setWatchlistStatus("Loading watchlist…");
    try {
      const response = await fetch("./api/watchlist", { cache: "no-store" });
      if (!response.ok) throw new Error(`Watchlist request failed (${response.status}).`);
      const data = await response.json();
      if (watchlistRefreshRequested) return;
      watchlistTickers = data.tickers;
      if (!watchlistTickers.includes(selectedTicker)) selectedTicker = null;
      renderHeatmap();
      renderSentimentTable();
      updateSentimentWatchlist(watchlistTickers);
      for (let i = 0; i < watchlistTickers.length; i++) {
        const ticker = watchlistTickers[i];
        setWatchlistStatus(`Calculating ${ticker} (${i + 1}/${watchlistTickers.length})…`);
        try {
          const forecast = await requestForecast(ticker);
          if (watchlistRefreshRequested) return;
          if (forecast.ticker !== ticker) throw new Error(`Unexpected ticker returned for ${ticker}.`);
          updateWatchlistForecast(forecast);
        } catch (error) {
          if (watchlistRefreshRequested) return;
          watchlistErrors[ticker] = error.message;
          if (selectedTicker === ticker) clearCardForecast(`Could not forecast ${ticker}: ${error.message}`);
        }
      }
      showWatchlistResult();
    } catch (error) {
      if (watchlistRefreshRequested) return;
      watchlistTickers = null;
      clearCardForecast(`Watchlist unavailable: ${error.message}`);
      setWatchlistStatus(`Watchlist unavailable: ${error.message}. Start the dashboard with python start_dashboard.py.`);
      document.getElementById("sentimentStatus").textContent = `Watchlist unavailable: ${error.message}.`;
    }
    renderHeatmap();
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

  const [predictions, metrics, tickerWinrate,
         sentimentPredictions, sentimentSnapshot] = await Promise.all([
    fetchCSV(DATA.predictions),
    fetchCSV(DATA.metrics),
    fetchCSV(DATA.tickerWinrate),
    fetchCSV(DATA.sentimentPredictions),
    fetchCSV(DATA.sentimentSnapshot),
  ]);

  state.predictions = predictions;
  state.metrics     = metrics;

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

  // Sort historical batch predictions for the separate saved-export heatmap.
  state.predictions.sort((a, b) => toNum(b.confidence) - toNum(a.confidence));

  renderAll();
  updateTimestamp();
  showToast("Data loaded", "success");
}

/* ============================================================================
   RENDER ORCHESTRATOR
   ============================================================================ */

function renderAll() {
  renderHeatmap();
  renderSentimentHeatmap();
  renderPredictionsTable();
  renderSentimentTable();
  renderMetricsGrid();
  renderAccuracyChart();
  renderBacktestStats();
  renderGauge();
  renderMetricsTable();
}

/* ============================================================================
   PREDICTIONS TABLE
   Sortable, filterable, searchable.
   ============================================================================ */

function renderPredictionsTable() {
  applyPredFilters();
  renderPredRows();
  document.getElementById("predCount").textContent =
    state.watchlistPredictions.length ? `${state.watchlistPredictions.length} tickers` : "No data";
}

function applyPredFilters() {
  const search = document.getElementById("searchInput").value.trim().toLowerCase();
  const dir    = document.getElementById("dirFilter").value;
  const conf   = document.getElementById("confFilter").value;

  state.predsFiltered = state.watchlistPredictions.filter(row => {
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
    const av = a[sortCol] ?? "", bv = b[sortCol] ?? "";
    const numeric = ["prob_up", "confidence", "holdout_accuracy"].includes(sortCol);
    const cmp = numeric ? toNum(av) - toNum(bv) : String(av).localeCompare(String(bv));
    return sortDir === "asc" ? cmp : -cmp;
  });
}

function renderPredRows() {
  const tbody   = document.getElementById("predsBody");
  const showing = document.getElementById("predsShowing");
  const rows    = state.predsFiltered;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="8" class="table__empty">${state.watchlistPredictions.length ? "No predictions match your filters." : "No current watchlist forecasts available."}</td></tr>`;
    showing.textContent = "";
    return;
  }

  tbody.innerHTML = rows.map(r => {
    const isUp  = r.direction === "up";
    const pUp   = toNum(r.prob_up);
    const conf  = toNum(r.confidence);
    const confPct = Math.round(conf * 100);
    const sig   = signalLabel(r);
    const accuracy = toNum(r.holdout_accuracy);

    return `
      <tr>
        <td><span class="ticker-chip">${esc(r.ticker || "–")}</span></td>
        <td class="mono">${esc(r.date || "–")}</td>
        <td>1 trading day</td>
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
          <span title="Historical holdout: ${r.holdout_samples} observations">
            ${isNaN(accuracy) ? "–" : (accuracy * 100).toFixed(1) + "%"}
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

  showing.textContent = `Showing ${rows.length} of ${state.watchlistPredictions.length} predictions`;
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
    renderPredictionsTable();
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
  const context = document.getElementById("metricsContext");
  const forecast = state.selectedForecast;
  const met = forecast?.forecasts.find(f => f.trading_days === 1);

  if (!met) {
    grid.innerHTML = "";
    badge.textContent = "";
    context.textContent = cardsMessage;
    return;
  }

  badge.textContent = forecast.computed_at
    ? `Last run: ${new Date(forecast.computed_at).toLocaleString()} (local)` : "Run time unavailable";
  context.textContent = `${forecast.ticker} · 1 trading day · price data ${forecast.as_of}. ` +
    `Holdout features ${met.holdout_start} to ${met.holdout_end}; ` +
    `last outcome ${met.holdout_outcome_end}; ${met.holdout_samples} observations.`;

  const items = [
    { label: "Accuracy",  value: met.holdout_accuracy, percent: true },
    { label: "Precision", value: met.holdout_precision, percent: true },
    { label: "Recall",    value: met.holdout_recall, percent: true },
    { label: "F1 Score",  value: met.holdout_f1 },
    { label: "AUC-ROC",   value: met.holdout_auc_roc },
  ];

  grid.innerHTML = items.map(item => {
    const n = toNum(item.value);
    const val = isNaN(n) ? "–" : item.percent ? pct(n) : n.toFixed(3);
    const cls = qualityClass(n, item.label === "AUC-ROC" ? 0.6 : 0.56,
      item.label === "AUC-ROC" ? 0.55 : 0.51);
    return `
    <div class="metric-item">
      <div class="metric-item__label">${item.label}</div>
      <div class="metric-item__value ${cls}">${val}</div>
    </div>`;
  }).join("");
}

/* ============================================================================
   ACCURACY HISTORY BAR CHART
   ============================================================================ */

function validBatchDate(value) {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const timestamp = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(timestamp) && new Date(timestamp).toISOString().slice(0, 10) === value;
}

function batchAccuracy(value) {
  if (value === null || value === undefined || String(value).trim() === "") return NaN;
  const accuracy = Number(value);
  return Number.isFinite(accuracy) && accuracy >= 0 && accuracy <= 1 ? accuracy : NaN;
}

function batchHistory() {
  const dated = state.metrics.filter(row => validBatchDate(row.date))
    .sort((a, b) => a.date.localeCompare(b.date));
  const invalidDates = state.metrics.filter(row => !validBatchDate(row.date));
  const chartable = dated.filter(row => !isNaN(batchAccuracy(row.accuracy)));
  return { dated, invalidDates, chartable, excluded: state.metrics.length - chartable.length };
}

function renderAccuracyChart() {
  const canvas = document.getElementById("accuracyChart");
  const empty  = document.getElementById("accuracyEmpty");
  const rows   = batchHistory().chartable.slice(-20);

  if (!rows.length) {
    canvas.classList.add("hidden");
    empty.classList.remove("hidden");
    return;
  }

  canvas.classList.remove("hidden");
  empty.classList.add("hidden");

  const data   = rows.map(r => batchAccuracy(r.accuracy));
  const labels = rows.map(r => r.date);

  drawBarChart(canvas, data, labels, "#4f8ef7", 0.5);
}

/* ============================================================================
   BACKTEST STAT LIST
   ============================================================================ */

function renderBacktestStats() {
  const list  = document.getElementById("backtestStats");
  const badge = document.getElementById("backtestBadge");
  const context = document.getElementById("backtestContext");
  const forecast = state.selectedForecast;
  const back = forecast?.backtest;

  if (!back || back.error) {
    list.innerHTML = "";
    badge.textContent = forecast?.computed_at
      ? `Last run: ${new Date(forecast.computed_at).toLocaleString()} (local)` : "";
    context.textContent = back?.error ? `Backtest unavailable for ${forecast.ticker}: ${back.error}`
      : forecast ? "Backtest unavailable. Restart the dashboard server and forecast again." : cardsMessage;
    return;
  }

  badge.textContent = forecast.computed_at
    ? `Last run: ${new Date(forecast.computed_at).toLocaleString()} (local)` : "Run time unavailable";
  context.textContent = `${forecast.ticker} · ${back.start} to ${back.end} · ` +
    `${(back.transaction_cost * 100).toFixed(2)}% per trade · ` +
    `${(back.risk_free_rate * 100).toFixed(1)}% annual risk-free rate.`;

  const cumRet  = toNum(back.cumulative_return);
  const annRet  = toNum(back.annualised_return);
  const mdd     = toNum(back.max_drawdown);
  const bh      = toNum(back.benchmark_return);

  const items = [
    { key: "Cumulative Return",    val: pct(back.cumulative_return), pos: cumRet >= 0 },
    { key: "Buy & Hold (no fees)", val: pct(back.benchmark_return), pos: bh >= 0 },
    { key: "Annualised Return",    val: pct(back.annualised_return), pos: annRet >= 0 },
    { key: "Annualised Volatility",val: pct(back.annualised_vol) },
    { key: "Sharpe Ratio",         val: isNaN(toNum(back.sharpe_ratio)) ? "–" : toNum(back.sharpe_ratio).toFixed(2), pos: toNum(back.sharpe_ratio) >= 0 },
    { key: "Max Drawdown",         val: pct(back.max_drawdown, true), pos: false, negative: true },
    { key: "Win Rate",             val: pct(back.win_rate), pos: toNum(back.win_rate) >= 0.5 },
    { key: "Position Changes",     val: back.total_trades },
    { key: "Days Simulated",       val: back.n_days },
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
  const result = state.selectedForecast?.backtest;
  const back = result && !result.error ? result : null;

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
  const status = document.getElementById("batchHistoryStatus");
  const history = batchHistory();
  const rows = [...history.dated].reverse().concat(history.invalidDates);
  status.textContent = `${history.chartable.length} valid dated accuracy records; ` +
    `${history.excluded} excluded from the chart for an invalid date or accuracy. ` +
    `${history.invalidDates.length} ${history.invalidDates.length === 1 ? "record has" : "records have"} an invalid or missing date.`;

  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="7" class="table__empty">No evaluation history yet. Run the pipeline to generate metrics.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map(r => {
    const acc = batchAccuracy(r.accuracy), auc = toNum(r.auc_roc);
    const date = validBatchDate(r.date) ? esc(r.date) : `Invalid date: ${esc(r.date || "missing")}`;
    const accuracy = isNaN(acc) ? `Invalid: ${esc(r.accuracy || "missing")}` : pct(acc);
    return `
      <tr>
        <td class="mono">${date}</td>
        <td class="mono" ${colorAttr(acc, 0.56, 0.51)}>${accuracy}</td>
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

  const yPos = v => PAD_T + chartH * (1 - v);

  const n = data.length;
  const barW = Math.max(2, (chartW / n) - 3);

  // Grid
  ctx.strokeStyle = "rgba(255,255,255,0.05)";
  ctx.lineWidth = 1;
  [0, 0.25, 0.5, 0.75, 1].forEach(t => {
    const y = PAD_T + (1 - t) * chartH;
    ctx.beginPath(); ctx.moveTo(PAD_L, y); ctx.lineTo(PAD_L + chartW, y); ctx.stroke();
    ctx.fillStyle = "rgba(139,147,168,0.6)";
    ctx.font = "10px sans-serif";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText((t * 100).toFixed(0) + "%", PAD_L - 4, y);
  });

  // Bars
  data.forEach((v, i) => {
    const x   = PAD_L + i * (chartW / n) + ((chartW / n) - barW) / 2;
    const y0  = yPos(0);
    const y1  = yPos(v);
    const top = Math.min(y0, y1), h = Math.abs(y0 - y1);
    if (!h) return;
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
  const labelStep = Math.max(1, Math.ceil(n / Math.max(1, Math.floor(chartW / 85))));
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
  const headers = ["Ticker", "Price Data Date", "Horizon Trading Days", "Signal", "Direction", "Prob Up %", "Holdout Accuracy %", "Score Distance %", "Holdout Samples"];
  const lines   = [headers.join(",")];
  rows.forEach(r => {
    const sig = signalLabel(r);
    lines.push([
      r.ticker, r.date, 1, sig.label, r.direction,
      isNaN(toNum(r.prob_up))    ? "" : (toNum(r.prob_up)    * 100).toFixed(1),
      isNaN(toNum(r.holdout_accuracy)) ? "" : (toNum(r.holdout_accuracy) * 100).toFixed(1),
      isNaN(toNum(r.confidence)) ? "" : (toNum(r.confidence) * 100).toFixed(0),
      r.holdout_samples,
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
