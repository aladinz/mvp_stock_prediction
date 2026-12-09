const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function calculator() {
  const fields = new Map();
  const elements = new Map();
  const form = {
    elements: { namedItem(name) {
      if (!fields.has(name)) fields.set(name, { value: "" });
      return fields.get(name);
    } },
    addEventListener() {},
  };
  const document = {
    getElementById(id) {
      if (id === "positionSizeForm") return form;
      if (!elements.has(id)) elements.set(id, { textContent: "", innerHTML: "" });
      return elements.get(id);
    },
  };
  const context = vm.createContext({
    document,
    FormData: class {},
    Intl,
    v3Text: value => String(value),
  });
  vm.runInContext(fs.readFileSync(
    path.join(__dirname, "..", "dashboard", "position_size.js"), "utf8"
  ), context);
  return {
    run: code => vm.runInContext(code, context),
    fields,
    result: elements.get("positionSizeResult") || document.getElementById("positionSizeResult"),
  };
}

test("position size respects the smaller of risk and account caps", () => {
  const app = calculator();
  const riskLimited = app.run(`calculatePositionSize({
    equity: 25000, risk_percent: 1, max_position_percent: 20,
    entry: 100, stop: 95, target: 110
  })`);
  assert.equal(riskLimited.shares, 50);
  assert.equal(riskLimited.positionValue, 5000);
  assert.equal(riskLimited.plannedRisk, 250);
  assert.equal(riskLimited.limitedBy, "risk budget");
  assert.equal(riskLimited.rewardRisk, 2);

  const capLimited = app.run(`calculatePositionSize({
    equity: 25000, risk_percent: 2, max_position_percent: 10,
    entry: 100, stop: 99, target: ""
  })`);
  assert.equal(capLimited.shares, 25);
  assert.equal(capLimited.limitedBy, "position-size cap");
  assert.equal(capLimited.targetReward, null);
});

test("position size rejects invalid long stops and targets", () => {
  const app = calculator();
  assert.throws(() => app.run(`calculatePositionSize({
    equity: 10000, risk_percent: 1, max_position_percent: 20,
    entry: 100, stop: 101, target: ""
  })`), /stop must be below/);
  assert.throws(() => app.run(`calculatePositionSize({
    equity: 10000, risk_percent: 1, max_position_percent: 20,
    entry: 100, stop: 95, target: 99
  })`), /target must be above/);
});

test("selected setup prefills calculator prices", () => {
  const app = calculator();
  app.run(`updatePositionCalculatorCandidate({
    ticker: "TEST",
    decision: { setup: { entry_low: 99, entry_high: 101, stop: 94, target_1: 106 } }
  })`);
  assert.equal(app.fields.get("entry").value, "100.00");
  assert.equal(app.fields.get("stop").value, "94.00");
  assert.equal(app.fields.get("target").value, "106.00");
  assert.match(app.result.textContent, /TEST setup prices loaded/);
});
