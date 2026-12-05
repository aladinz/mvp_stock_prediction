const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function dashboard(responses) {
  const elements = new Map();
  function element() {
    return {
      value: "", innerHTML: "", textContent: "", events: {},
      addEventListener(name, callback) { this.events[name] = callback; },
      querySelectorAll() { return []; },
      querySelector() { return element(); },
    };
  }
  const document = {
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
  };
  document.getElementById("rankingHorizon").value = "5";
  document.getElementById("rankingSort").value = "score";
  const context = vm.createContext({
    document,
    fetch: async (url, options) => {
      const body = options && JSON.parse(options.body);
      const result = await responses(url, body);
      return { ok: !(result instanceof Error), json: async () => result instanceof Error ? { error: result.message } : result };
    },
    esc: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;"),
    forecastQueue: Promise.resolve(), state: { watchlistPredictions: [] },
    watchlistTickers: null, watchlistErrors: {}, selectedTicker: null, recentSentiment: {},
    renderWatchlistForecasts() {}, renderPredictionsTable() {}, renderSentimentHeatmap() {},
    renderHeatmap() {}, renderSentimentTable() {}, clearCardForecast() {}, setWatchlistStatus() {},
    showWatchlistResult() {}, updateWatchlistForecast() {}, loadEvaluationHistory: async () => {},
    renderV3Opportunities() {}, renderV3Candidate() {}, renderJournalActions() {}, clearV3Candidate() {}, clearMarketIntelligence() {},
    loadMarketIntelligence() {}, loadPortfolio() {},
  });
  const source = fs.readFileSync(path.join(__dirname, "..", "dashboard", "opportunities.js"), "utf8")
    .replace(/loadOpportunityHistory\(\);\s*loadPortfolio\(\);\s*updateOpportunityWatchlist\(\);\s*$/, "");
  vm.runInContext(source, context);
  vm.runInContext(`renderCandidate = row => { document.getElementById("autoSelected").textContent = row.ticker; }`, context);
  return { elements, run: code => vm.runInContext(code, context), el: id => document.getElementById(id) };
}

function candidate(ticker, score) {
  return {
    ticker, horizon: 5, as_of: "2026-12-04", recorded_at: "2026-12-05T16:00:00Z",
    trade_score: score == null ? null : { score, classification: "Medium Conviction", risk_multiplier: 0.9 },
    market: { regime: "BULL" }, forecast: {},
    factors: { trend_score: 80, relative_strength: "Outperformer", rs_spy: 0.08, rs_qqq: 0.04, trend_contributors: {} },
    sentiment: score == null ? { error: "No news <available>" } : { sentiment: "positive", score: 0.4 },
    metadata: {},
  };
}

test("ranking sorts scores, excludes unavailable sentiment, and escapes errors", () => {
  const app = dashboard(() => { throw new Error("Unexpected request"); });
  app.run(`opportunityRows = ${JSON.stringify([candidate("LOW", 60), candidate("HIGH", 80), candidate("NONE", null)])}`);
  app.run("renderOpportunities()");
  const top = app.el("topOpportunities").innerHTML;
  assert.ok(top.indexOf("HIGH") < top.indexOf("LOW"));
  assert.ok(!top.includes("NONE"));
  assert.match(app.el("rankingBody").innerHTML, /Unranked/);
  assert.match(app.el("rankingBody").innerHTML, /No news &lt;available&gt;/);
  app.el("rankingSort").value = "ticker";
  app.run("renderOpportunities()");
  assert.ok(app.el("rankingBody").innerHTML.indexOf("HIGH") < app.el("rankingBody").innerHTML.indexOf("LOW"));
});

test("watchlist uses one market snapshot and surfaces individual failures", async () => {
  const requests = [];
  const market = { snapshot_id: "one", regime: "BULL", as_of: "2026-12-04", computed_at: "now",
    rule_agreement: 0.75, vix: 18, rules: { "SPY above 50 EMA": true } };
  const summary = { samples: 0, profit_factor: null, average_gain: null, average_loss: null, expected_value: null,
    win_rate: null, average_holding_period: null, sectors: [], regimes: [], score_buckets: [], best: [], worst: [], missed: [] };
  const app = dashboard((url, body) => {
    requests.push({ url, body });
    if (url === "./api/market-regime") return market;
    if (url === "./api/watchlist") return { tickers: ["GOOD", "BAD"] };
    if (url === "./api/opportunity-history") return { rows: [], total: 0, summary };
    if (url === "./api/opportunity") return body.ticker === "GOOD" ? candidate("GOOD", 70) : new Error("Price unavailable");
    throw new Error(`Unexpected ${url}`);
  });
  await app.run("updateOpportunityWatchlist()");
  assert.match(app.el("opportunityStatus").textContent, /1 ranked, 1 unranked/);
  assert.match(app.el("rankingBody").innerHTML, /Price unavailable/);
  assert.match(app.el("opportunityMetrics").innerHTML, /Sharpe Ratio.*Unavailable/);
  assert.deepEqual(requests.filter(item => item.body).map(item => item.body.market_snapshot), ["one", "one"]);
  assert.deepEqual(requests.filter(item => item.body).map(item => item.body.horizon), [5, 5]);
  assert.equal(app.el("autoSelected").textContent, "GOOD");
});

test("manual analysis in progress is not replaced by auto-selection", async () => {
  let releaseWatchlist, releaseManual;
  const watchlistGate = new Promise(resolve => { releaseWatchlist = resolve; });
  const manualGate = new Promise(resolve => { releaseManual = resolve; });
  const market = { snapshot_id: "one", regime: "BULL", as_of: "2026-12-04", computed_at: "now",
    rule_agreement: 0.75, vix: 18, rules: {} };
  const summary = { samples: 0, sectors: [], regimes: [], score_buckets: [], best: [], worst: [], missed: [] };
  const app = dashboard(async (url, body) => {
    if (url === "./api/market-regime") return market;
    if (url === "./api/watchlist") return { tickers: ["GOOD"] };
    if (url === "./api/opportunity-history") return { rows: [], total: 0, summary };
    if (url === "./api/opportunity") {
      await (body.ticker === "GOOD" ? watchlistGate : manualGate);
      return { ...candidate(body.ticker, 70), market };
    }
    throw new Error(`Unexpected ${url}`);
  });
  const refresh = app.run("updateOpportunityWatchlist()");
  await new Promise(resolve => setImmediate(resolve));
  app.el("candidateTicker").value = "OTHER";
  const manual = app.el("candidateForm").events.submit({ preventDefault() {}, currentTarget: { querySelector: () => ({}) } });
  releaseWatchlist();
  await refresh;
  assert.equal(app.el("autoSelected").textContent, "");
  releaseManual();
  await manual;
  assert.equal(app.el("autoSelected").textContent, "OTHER");
});

test("a static server produces a clear launcher error", async () => {
  const app = dashboard(() => {});
  app.run(`fetch = async () => ({ status: 404, headers: { get: () => "text/html" } })`);
  await assert.rejects(app.run(`opportunityJSON("./api/watchlist")`), /restart with python start_dashboard\.py/);
});
