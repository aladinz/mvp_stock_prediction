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
    ticker, as_of: date,
    forecasts: [
      { trading_days: 5, prob_up: 0.99, holdout_accuracy: 0.99, holdout_samples: 20 },
      { trading_days: 1, prob_up: probUp, holdout_accuracy: accuracy, holdout_samples: 30 },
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
  resolve();
  await pending;
  assert.match(app.el("predsBody").innerHTML, /RPRX/);
  assert.doesNotMatch(app.el("predsBody").innerHTML, /AMZN|HOOD/);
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
