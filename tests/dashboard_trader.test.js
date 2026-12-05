const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function dashboard(portfolio = null) {
  const elements = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      value: "", innerHTML: "", textContent: "",
      addEventListener() {}, querySelectorAll() { return []; }, querySelector() { return {}; },
    });
    return elements.get(id);
  } };
  const context = vm.createContext({
    document, activeCandidate: null, opportunityMarket: null, clearTradeValidation() {},
    esc: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;"),
    opportunityJSON: async () => portfolio,
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "trader.js"), "utf8"), context);
  if (!portfolio) vm.runInContext("loadPortfolio = async () => {}", context);
  return { run: code => vm.runInContext(code, context), el: id => document.getElementById(id) };
}

test("decision panel displays four outlooks, score risk adjustment and setup", () => {
  const app = dashboard();
  const candidate = {
    ticker: "TEST", horizon: 5, recorded_at: "2026-12-05T00:00:00Z",
    factors: { relative_strength: "Outperformer", atr_fraction: 0.03 },
    metadata: { sector: "Technology", earnings_date: "2026-12-15" },
    market: { regime: "BULL" }, trade_score: { score: 63, classification: "Weak Edge",
      components: { trend: 80, relative_strength: 40, model: 60, volume: 80, sentiment: 100 } },
    coach: { samples: 3, available: false },
    decision: {
      outlooks: [1, 5, 10, 21].map(day => ({ trading_days: day, prob_up: 0.6, score_distance: 0.2 })),
      horizon_agreement: "Bullish across all horizons",
      agreement_count: 4, agreement_direction: "up",
      setup: { horizon: 5, entry_low: 99, entry_high: 101, stop: 94, target_1: 106, target_2: 112, reward_risk_1: 1, reward_risk_2: 2 },
      explanation: { before_risk: 70, risk_multiplier: 0.9, risk_adjustment: -7, score: 63,
        contributions: { trend: 30, relative_strength: 15, model: 12, volume: 8, sentiment: 5 } },
    },
  };
  app.run(`renderV3Candidate(${JSON.stringify(candidate)})`);
  assert.match(app.el("predictionOutlook").innerHTML, /1-day outlook.*5-day outlook.*10-day outlook.*21-day outlook/);
  assert.match(app.el("tradeSetup").innerHTML, /10 calendar days.*Moderate earnings risk/);
  assert.match(app.el("scoreExplanation").innerHTML, /Sentiment.*5.00 \/ 5.*ATR adjustment: -7.00/);
  assert.match(app.el("coachInsight").textContent, /at least 20 required/);
  app.run(`clearV3Candidate("Refreshing")`);
  assert.equal(app.el("tradeSetup").textContent, "Refreshing");
  assert.equal(app.el("predictionOutlook").textContent, "Refreshing");
});

test("risk labels cover boundaries and missing earnings", () => {
  const app = dashboard();
  const candidate = { recorded_at: "2026-12-05T00:00:00Z", metadata: { earnings_date: "2026-12-12" } };
  app.run(`var sample = ${JSON.stringify(candidate)}`);
  assert.equal(app.run("earningsInfo(sample).risk"), "High");
  app.run(`sample.metadata.earnings_date = "2026-12-26"`);
  assert.equal(app.run("earningsInfo(sample).risk"), "Moderate");
  app.run(`sample.metadata.earnings_date = "2026-12-27"`);
  assert.equal(app.run("earningsInfo(sample).risk"), "Low");
  app.run(`sample.metadata.earnings_date = "2026-12-04"`);
  assert.equal(app.run("earningsInfo(sample).risk"), null);
  assert.equal(app.run("volatilityRisk(0.02)"), "Low");
  assert.equal(app.run("volatilityRisk(0.05)"), "Moderate");
  assert.equal(app.run("volatilityRisk(0.051)"), "High");
});

test("action list does not suggest unranked candidates", () => {
  const app = dashboard();
  app.run(`renderV3Opportunities([{ticker:"<NONE>",trade_score:null}], {regime:"BEAR"})`);
  assert.match(app.el("actionList").innerHTML, /unranked/);
  assert.doesNotMatch(app.el("actionList").innerHTML, /Review &lt;NONE&gt;/);
  assert.match(app.el("v3Heatmap").innerHTML, /&lt;NONE&gt;/);
});

test("best setups contain only the top three ranked candidates", () => {
  const app = dashboard();
  const rows = ["AAA", "BBB", "CCC", "DDD"].map((ticker, index) => ({
    ticker, trade_score: { score: 80 - index * 10 },
    factors: { trend_score: 80, rs_spy: 0.02, atr_fraction: 0.03 },
    metadata: { sector: "Technology" },
  }));
  app.run(`renderV3Opportunities(${JSON.stringify(rows)}, {regime:"BULL"})`);
  assert.match(app.el("bestSetups").innerHTML, /AAA.*BBB.*CCC/);
  assert.doesNotMatch(app.el("bestSetups").innerHTML, /DDD/);
});

test("selecting a setup card shows its levels and summary and focuses the setup", () => {
  const app = dashboard();
  const button = {
    dataset: { bestTicker: "BBB" },
    addEventListener(name, callback) { this[name] = callback; },
  };
  app.el("bestSetups").querySelectorAll = () => [button];
  let focused = false;
  app.el("tradeSetupHeading").focus = () => { focused = true; };
  app.run("var renderCandidate = row => renderV3Candidate(row)");
  const row = {
    ticker: "BBB", as_of: "2026-12-04", horizon: 5, recorded_at: "2026-12-05T00:00:00Z",
    factors: { trend_score: 80, relative_strength: "Outperformer", rs_spy: 0.02, atr_fraction: 0.03 },
    metadata: { sector: "Technology" }, market: { regime: "BULL" },
    trade_score: { score: 80, classification: "High Conviction", components: { trend: 80 } },
    decision: {
      outlooks: [], horizon_agreement: "Mixed outlook", agreement_count: 2, agreement_direction: "mixed",
      setup: { horizon: 5, entry_low: 99, entry_high: 101, stop: 94, target_1: 106, target_2: 112, reward_risk_1: 1, reward_risk_2: 2 },
      explanation: null,
    },
  };
  app.run(`renderV3Opportunities(${JSON.stringify([row])}, {regime:"BULL"})`);
  button.click();
  assert.equal(app.run("activeCandidate.ticker"), "BBB");
  assert.equal(focused, true);
  assert.match(app.el("tradeSetup").innerHTML, /BBB.*Trade score.*80.0.*Trend.*80.*Outperformer.*BULL/);
  assert.match(app.el("tradeSetup").innerHTML, /Entry.*99.00.*Initial stop.*94.00.*Target 1.*106.00.*Target 2.*112.00/);
});

test("available coach statistics are displayed and dynamic text is escaped", () => {
  const app = dashboard();
  const candidate = {
    ticker: "<TEST>", as_of: "2026-12-04", horizon: 5, recorded_at: "2026-12-05T00:00:00Z",
    factors: { trend_score: 70, relative_strength: "Neutral", atr_fraction: 0.03 },
    metadata: { sector: "<unsafe>", earnings_date: null }, market: { regime: "BULL" },
    trade_score: { score: 60, classification: "Weak Edge", components: { trend: 70 } },
    decision: { outlooks: [], horizon_agreement: "Mixed", agreement_count: 2, agreement_direction: "mixed", setup: null, explanation: null },
    coach: { samples: 20, available: true, win_rate: 0.6, average_gain: 0.04, average_loss: -0.02,
      best_regime: { regime: "BULL" }, worst_regime: { regime: "BEAR" } },
  };
  app.run(`renderV3Candidate(${JSON.stringify(candidate)})`);
  assert.match(app.el("tradeSetup").innerHTML, /&lt;TEST&gt;.*ATR-derived levels are not positive/);
  assert.match(app.el("decisionSummary").innerHTML, /&lt;unsafe&gt;/);
  assert.match(app.el("coachInsight").innerHTML, /Matching prior snapshots.*20.*Win rate.*60.00%.*BULL.*BEAR/);
});

test("portfolio summary preserves context and escapes holding-derived text", async () => {
  const portfolio = { holdings: [], context: {
    sectors: [{ name: "<Sector>", fraction: 0.5, level: "High" }], industries: [], duplicates: [],
    correlations: [], etf_overlaps: [], candidate_held: false, candidate_sector_exposure: null,
    candidate_etf_overlap: [], price_data_unavailable: [], correlation_unavailable: [],
  } };
  const app = dashboard(portfolio);
  await app.run("loadPortfolio(null)");
  assert.match(app.el("portfolioStatus").textContent, /0 locally stored holdings/);
  assert.match(app.el("portfolioSummary").innerHTML, /Manual sector exposure.*&lt;Sector&gt;: 50.00% \(High\)/);
  assert.match(app.el("portfolioSummary").innerHTML, /ETF constituent coverage may be incomplete/);
});
