const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function dashboard() {
  const elements = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      value: "", innerHTML: "", textContent: "",
      addEventListener() {}, querySelectorAll() { return []; }, querySelector() { return {}; },
    });
    return elements.get(id);
  } };
  const context = vm.createContext({
    document, activeCandidate: null, opportunityMarket: null,
    esc: value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;"),
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "trader.js"), "utf8"), context);
  vm.runInContext("loadPortfolio = async () => {}", context);
  return { run: code => vm.runInContext(code, context), el: id => document.getElementById(id) };
}

test("decision panel displays four outlooks, score risk adjustment and setup", () => {
  const app = dashboard();
  const candidate = {
    ticker: "TEST", horizon: 5, recorded_at: "2026-12-05T00:00:00Z",
    factors: { relative_strength: "Outperformer", atr_fraction: 0.03 },
    metadata: { sector: "Technology", earnings_date: "2026-12-15" },
    market: { regime: "BULL" }, trade_score: { score: 63, classification: "Weak Edge" },
    coach: { samples: 3, available: false },
    decision: {
      outlooks: [1, 5, 10, 21].map(day => ({ trading_days: day, prob_up: 0.6, score_distance: 0.2 })),
      horizon_agreement: "Bullish across all horizons",
      setup: { horizon: 5, entry_low: 99, entry_high: 101, stop: 94, target_1: 106, target_2: 112, reward_risk_1: 1, reward_risk_2: 2 },
      explanation: { before_risk: 70, risk_multiplier: 0.9, risk_adjustment: -7, score: 63,
        contributions: { trend: 30, relative_strength: 15, model: 12, volume: 8, sentiment: 5 } },
    },
  };
  app.run(`renderV3Candidate(${JSON.stringify(candidate)})`);
  assert.match(app.el("predictionOutlook").innerHTML, /1-day:.*5-day:.*10-day:.*21-day:/);
  assert.match(app.el("tradeSetup").innerHTML, /10 calendar days/);
  assert.match(app.el("scoreExplanation").innerHTML, /Sentiment: 5.00 \/ 5.*ATR adjustment: -7.00/);
  assert.match(app.el("coachInsight").textContent, /at least 20 required/);
  app.run(`clearV3Candidate("Refreshing")`);
  assert.equal(app.el("tradeSetup").textContent, "Refreshing");
  assert.equal(app.el("predictionOutlook").textContent, "Refreshing");
});

test("action list does not suggest unranked candidates", () => {
  const app = dashboard();
  app.run(`renderV3Opportunities([{ticker:"<NONE>",trade_score:null}], {regime:"BEAR"})`);
  assert.match(app.el("actionList").innerHTML, /unranked/);
  assert.doesNotMatch(app.el("actionList").innerHTML, /Review &lt;NONE&gt;/);
  assert.match(app.el("v3Heatmap").innerHTML, /&lt;NONE&gt;/);
});
