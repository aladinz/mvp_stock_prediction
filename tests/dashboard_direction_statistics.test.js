const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function dashboard(fetch) {
  const elements = new Map();
  const renderCalls = [];
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      value: "", innerHTML: "", textContent: "", events: {},
      addEventListener(name, callback) { this.events[name] = callback; },
    });
    return elements.get(id);
  } };
  document.getElementById("directionPeriod").value = "60";
  document.getElementById("rankingHorizon").value = "10";
  let activeCandidate = null;
  const context = vm.createContext({
    document, fetch, URLSearchParams,
    v3Text: value => String(value),
    insightItem: (label, value, detail, tone) => `<span class="${tone || ""}">${label}: ${value};</span>`,
    insightGrid: items => items.join(""),
    opportunityMarket: null,
    opportunityJSON: async () => ({ snapshot_id: "market-1" }),
    requestCandidate: async (ticker, horizon) => ({ ticker, horizon }),
    renderCandidate: (candidate, syncDirection) => renderCalls.push({ candidate, syncDirection }),
    activeCandidate,
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "direction_statistics.js"), "utf8"), context);
  return { el: id => document.getElementById(id), run: code => vm.runInContext(code, context), renderCalls };
}

const response = data => ({
  ok: true, headers: { get: () => "application/json" }, json: async () => data,
});
const data = ticker => ({
  ticker, period: 60, sessions: 3, as_of: "2020-01-06", up_rate: 33.333,
  down_rate: 33.333, flat_count: 1, average_up_move: 2, average_down_move: -1,
});

test("renders historical frequencies, sample, and unavailable moves", async () => {
  const urls = [];
  const app = dashboard(async url => { urls.push(url); return response({ ...data("TEST"), average_down_move: null }); });
  app.el("directionTicker").value = "test";
  await app.el("directionForm").events.submit({ preventDefault() {} });
  assert.match(urls[0], /ticker=TEST&period=60/);
  assert.match(app.el("directionResult").innerHTML, /3 of 60 trading days/);
  assert.match(app.el("directionResult").innerHTML, /UP 33.33% · DOWN 33.33%/);
  assert.match(app.el("directionResult").innerHTML, /Average DOWN move: Unavailable/);
  assert.match(app.el("directionResult").innerHTML, /1 unchanged day/);
  assert.match(app.el("directionResult").innerHTML, /signal--bullish">UP rate:/);
  assert.match(app.el("directionResult").innerHTML, /signal--bullish">Average UP move:/);
  assert.match(app.el("directionResult").innerHTML, /signal--bearish">DOWN rate:/);
  assert.match(app.el("directionResult").innerHTML, /signal--neutral">Average DOWN move:/);
  app.el("directionPeriod").value = "120";
  await app.el("directionPeriod").events.change();
  assert.match(urls[1], /period=120/);
});

test("stock direction statistics refreshes the prediction outlook candidate", async () => {
  const app = dashboard(async () => response(data("TEST")));
  app.el("directionTicker").value = "test";
  await app.el("directionForm").events.submit({ preventDefault() {} });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(app.renderCalls.length, 1);
  assert.deepEqual(
    JSON.parse(JSON.stringify(app.renderCalls[0].candidate)),
    { ticker: "TEST", horizon: 10 },
  );
  assert.equal(app.renderCalls[0].syncDirection, false);
});

test("ignores stale requests after selecting another ticker or editing the input", async () => {
  const pending = [];
  const app = dashboard(() => new Promise(resolve => pending.push(resolve)));
  app.run('selectDirectionTicker("FIRST")');
  app.run('selectDirectionTicker("SECOND")');
  pending[1](response(data("SECOND")));
  await new Promise(resolve => setImmediate(resolve));
  pending[0](response(data("FIRST")));
  await new Promise(resolve => setImmediate(resolve));
  assert.match(app.el("directionResult").innerHTML, /SECOND/);
  app.run('selectDirectionTicker("THIRD")');
  app.el("directionTicker").events.input();
  pending[2](response(data("THIRD")));
  await new Promise(resolve => setImmediate(resolve));
  assert.match(app.el("directionResult").textContent, /Submit the ticker/);
});
