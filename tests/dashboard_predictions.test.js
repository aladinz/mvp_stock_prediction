const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function dashboard() {
  const elements = new Map();
  const headers = ["ticker", "prob_up", "holdout_accuracy", "date"].map(col => {
    const header = element();
    header.dataset = { col };
    return header;
  });
  let exported;
  let tickers = [];
  let forecasts = {};
  let watchlistResponse;

  function element() {
    return {
      value: "", innerHTML: "", textContent: "", children: [], events: {},
      classList: { add() {}, remove() {} },
      addEventListener(event, callback) { this.events[event] = callback; },
      appendChild(child) { this.children.push(child); },
      removeChild() {},
      click() {},
      querySelector() { return element(); },
      getContext() { return { clearRect() {}, beginPath() {}, arc() {}, stroke() {}, fillText() {} }; },
      width: 180, height: 100,
    };
  }
  const document = {
    body: element(),
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    createElement: element,
    querySelectorAll() { return headers; },
  };
  const context = vm.createContext({
    document,
    window: { addEventListener() {} },
    Blob,
    URL: { createObjectURL(blob) { exported = blob; return "blob:test"; }, revokeObjectURL() {} },
    fetch: async (url, options) => {
      if (url === "./api/watchlist") {
        if (watchlistResponse) await watchlistResponse;
        return { ok: true, json: async () => ({ tickers }) };
      }
      if (url === "./api/forecast") {
        const ticker = JSON.parse(options.body).ticker;
        const result = await forecasts[ticker];
        return { ok: !(result instanceof Error), json: async () =>
          result instanceof Error ? { error: result.message } : result };
      }
      throw new Error(`Unexpected request: ${url}`);
    },
    setTimeout, clearTimeout,
  });
  const file = path.join(__dirname, "..", "dashboard", "app.js");
  const source = fs.readFileSync(file, "utf8").replace(
    /loadAll\(\);\s*updateWatchlist\(\);\s*loadEvaluationHistory\(\);\s*$/,
    ""
  );
  vm.runInContext(source, context);
  vm.runInContext(`
    renderHeatmap = () => {};
    renderSentimentTable = () => {};
    renderSentimentHeatmap = () => {};
    updateSentimentWatchlist = () => {};
    lookupSentiment = () => {};
    loadEvaluationHistory = () => {};
    showToast = () => {};
  `, context);
  return {
    context, elements, headers,
    setWatchlist(value) { tickers = value; },
    setForecasts(value) { forecasts = value; },
    setWatchlistResponse(value) { watchlistResponse = value; },
    exported() { return exported; },
    run(code) { return vm.runInContext(code, context); },
    el(id) { return document.getElementById(id); },
  };
}

function forecast(ticker, probUp, accuracy, date = "2026-12-04") {
  return {
    ticker, as_of: date, computed_at: "2026-12-05T16:19:00Z",
    backtest: {
      start: "2025-12-01", end: date, transaction_cost: 0.001, risk_free_rate: 0.05,
      cumulative_return: 0.12, benchmark_return: 0.09, annualised_return: 0.1,
      annualised_vol: 0.2, sharpe_ratio: 0.25, max_drawdown: -0.05,
      win_rate: 0.54, total_trades: 40, n_days: 200,
    },
    forecasts: [
      { trading_days: 5, prob_up: 0.99, holdout_accuracy: 0.99, holdout_samples: 20 },
      { trading_days: 1, prob_up: probUp, holdout_accuracy: accuracy, holdout_samples: 30,
        holdout_precision: 0.5, holdout_recall: 0.6, holdout_f1: 0.55, holdout_auc_roc: 0.65,
        holdout_start: "2025-11-30", holdout_end: "2026-12-03", holdout_outcome_end: date },
    ],
  };
}

test("watchlist forecasts replace batch predictions, with filters, sorting and export", async () => {
  const app = dashboard();
  app.run(`state.predictions = [{ ticker: "STALE", date: "2020-01-01", confidence: 1 }]`);
  app.setWatchlist(["AMZN", "NVDA", "HOOD"]);
  app.setForecasts({
    AMZN: forecast("AMZN", 0.6, 0.7, "2026-12-05"),
    NVDA: forecast("NVDA", 0.3, 0.55),
    HOOD: new Error("No price data"),
  });
  await app.run("updateWatchlist()");

  assert.match(app.el("predsBody").innerHTML, /AMZN/);
  assert.match(app.el("predsBody").innerHTML, /NVDA/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /STALE|HOOD|99\.0%/);
  assert.match(app.el("predsBody").innerHTML, /70\.0%/);
  assert.match(app.el("predsStatus").textContent, /HOOD: No price data/);
  assert.equal(app.el("predCount").textContent, "2 tickers");
  assert.equal(app.run("state.predictions[0].ticker"), "STALE");
  assert.match(app.el("metricsContext").textContent, /AMZN/);
  assert.match(app.el("backtestContext").textContent, /AMZN/);
  assert.match(app.el("metricsGrid").innerHTML, /70\.0%/);
  assert.equal(app.el("metricsBadge").textContent, app.el("backtestBadge").textContent);
  assert.match(app.el("backtestStats").innerHTML, /Buy & Hold \(no fees\)/);
  app.run(`renderForecast(state.watchlistPredictions.find(row => row.ticker === "NVDA").forecast)`);
  assert.match(app.el("metricsContext").textContent, /NVDA/);
  assert.match(app.el("backtestContext").textContent, /NVDA/);
  assert.match(app.el("metricsGrid").innerHTML, /55\.0%/);

  app.el("dirFilter").value = "up";
  app.el("dirFilter").events.input();
  assert.match(app.el("predsBody").innerHTML, /AMZN/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /NVDA/);
  app.el("dirFilter").value = "";
  app.el("searchInput").value = "nvd";
  app.el("searchInput").events.input();
  app.run("exportPredictionsCSV()");
  const csv = await app.exported().text();
  assert.match(csv, /NVDA,2026-12-04,1,.*30/);
  assert.doesNotMatch(csv, /AMZN|STALE|HOOD/);
  assert.match(csv, /Holdout Accuracy %/);
  app.el("searchInput").value = "";
  app.el("confFilter").value = "high";
  app.el("confFilter").events.input();
  assert.doesNotMatch(app.el("predsBody").innerHTML, /AMZN|NVDA/);
  app.el("confFilter").value = "";
  app.el("confFilter").events.input();
  app.headers[2].events.click();
  assert.ok(app.el("predsBody").innerHTML.indexOf("NVDA") < app.el("predsBody").innerHTML.indexOf("AMZN"));
  app.headers[3].events.click();
  assert.ok(app.el("predsBody").innerHTML.indexOf("NVDA") < app.el("predsBody").innerHTML.indexOf("AMZN"));
});

test("refresh clears old rows before loading and manual recovery clears ticker error", async () => {
  const app = dashboard();
  app.setWatchlist(["AMZN", "HOOD"]);
  app.setForecasts({ AMZN: forecast("AMZN", 0.6, 0.7), HOOD: new Error("Unavailable") });
  await app.run("updateWatchlist()");
  app.setForecasts({ HOOD: forecast("HOOD", 0.4, 0.6) });
  app.el("forecastTicker").value = "hood";
  await app.el("forecastForm").events.submit({ preventDefault() {}, currentTarget: app.el("forecastForm") });
  assert.match(app.el("predsBody").innerHTML, /HOOD/);
  assert.doesNotMatch(app.el("predsStatus").textContent, /Unavailable/);

  let resolve;
  app.setWatchlistResponse(new Promise(r => { resolve = r; }));
  app.setWatchlist(["RPRX"]);
  app.setForecasts({ RPRX: forecast("RPRX", 0.7, 0.8, "2026-12-05") });
  const pending = app.run("updateWatchlist()");
  assert.doesNotMatch(app.el("predsBody").innerHTML, /AMZN|HOOD/);
  assert.match(app.el("predsStatus").textContent, /Loading watchlist/);
  assert.equal(app.el("metricsBadge").textContent, "");
  assert.equal(app.el("backtestBadge").textContent, "");
  assert.match(app.el("backtestContext").textContent, /Calculating/);
  resolve();
  await pending;
  assert.match(app.el("predsBody").innerHTML, /RPRX/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /AMZN|HOOD/);
});

test("backtest errors are displayed without hiding the model evaluation", async () => {
  const app = dashboard();
  const bad = forecast("AMZN", 0.6, 0.7);
  bad.backtest = { error: "Missing opening prices" };
  app.setWatchlist(["AMZN"]);
  app.setForecasts({ AMZN: bad });
  await app.run("updateWatchlist()");
  assert.match(app.el("metricsGrid").innerHTML, /70\.0%/);
  assert.match(app.el("backtestContext").textContent, /Missing opening prices/);
  assert.equal(app.el("backtestStats").innerHTML, "");
});

test("manual ticker selection and forecast failures never leave stale cards", async () => {
  const app = dashboard();
  app.setWatchlist(["AMZN"]);
  app.setForecasts({ AMZN: forecast("AMZN", 0.6, 0.7), OTHER: forecast("OTHER", 0.4, 0.6) });
  await app.run("updateWatchlist()");
  app.el("forecastTicker").value = "OTHER";
  await app.el("forecastForm").events.submit({ preventDefault() {}, currentTarget: app.el("forecastForm") });
  assert.match(app.el("metricsContext").textContent, /OTHER/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /OTHER/);

  app.setForecasts({ OTHER: new Error("Market data unavailable") });
  await app.el("forecastForm").events.submit({ preventDefault() {}, currentTarget: app.el("forecastForm") });
  assert.match(app.el("metricsContext").textContent, /Market data unavailable/);
  assert.match(app.el("backtestContext").textContent, /Market data unavailable/);
  assert.equal(app.el("metricsBadge").textContent, "");
  assert.equal(app.el("backtestBadge").textContent, "");
});

test("no successful watchlist forecasts leaves an explicit card error", async () => {
  const app = dashboard();
  app.setWatchlist(["AMZN"]);
  app.setForecasts({ AMZN: new Error("Market data unavailable") });
  await app.run("updateWatchlist()");
  assert.match(app.el("metricsContext").textContent, /AMZN: Market data unavailable/);
  assert.match(app.el("backtestContext").textContent, /AMZN: Market data unavailable/);
});

test("a queued refresh discards results from the previous watchlist", async () => {
  const app = dashboard();
  let resolveForecast;
  app.setWatchlist(["AMZN"]);
  app.setForecasts({ AMZN: new Promise(r => { resolveForecast = r; }) });
  const first = app.run("updateWatchlist()");
  await new Promise(setImmediate);
  app.setWatchlist(["RPRX"]);
  app.setForecasts({ RPRX: forecast("RPRX", 0.7, 0.8) });
  app.run("updateWatchlist()");
  assert.match(app.el("predsStatus").textContent, /Refresh queued/);
  resolveForecast(forecast("AMZN", 0.6, 0.7));
  await first;
  await app.run("watchlistRun");
  assert.match(app.el("predsBody").innerHTML, /RPRX/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /AMZN/);
});

test("batch history sorts valid dates and reports records excluded from the chart", () => {
  const app = dashboard();
  app.run(`
    state.metrics = [
      {date: "2026-03-010", accuracy: "0.58"},
      {date: "2026-03-09", accuracy: "0.57"},
      {date: "2026-03-06", accuracy: "0.54"},
      {date: "2026-02-29", accuracy: "0.5"},
      {date: "2026-03-08", accuracy: "1.5"},
    ];
    drawBarChart = (canvas, data, labels) => { globalThis.bars = {data, labels}; };
    renderMetricsTable();
    renderAccuracyChart();
  `);
  assert.deepEqual(Array.from(app.run("bars.labels")), ["2026-03-06", "2026-03-09"]);
  assert.deepEqual(Array.from(app.run("bars.data")), [0.54, 0.57]);
  const html = app.el("metricsBody").innerHTML;
  assert.ok(html.indexOf("2026-03-09") < html.indexOf("2026-03-06"));
  assert.ok(html.indexOf("2026-03-06") < html.indexOf("Invalid date: 2026-03-010"));
  assert.match(html, /Invalid date: 2026-02-29/);
  assert.match(html, /Invalid: 1\.5/);
  assert.match(app.el("batchHistoryStatus").textContent, /3 excluded/);
  assert.match(app.el("batchHistoryStatus").textContent, /2 records have an invalid/);
});

test("batch accuracy chart uses a zero-to-one-hundred percent axis", () => {
  const app = dashboard();
  const labels = [];
  const ctx = {
    scale() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {},
    fill() {}, quadraticCurveTo() {}, closePath() {}, setLineDash() {},
    fillText(label) { labels.push(label); },
  };
  const canvas = app.el("accuracyChart");
  canvas.getContext = () => ctx;
  canvas.getBoundingClientRect = () => ({width: 800, height: 200});
  app.run("drawBarChart(document.getElementById('accuracyChart'), [0.58], ['2026-03-09'], '#000', 0.5)");
  assert.deepEqual(labels.slice(0, 5), ["0%", "25%", "50%", "75%", "100%"]);
});
