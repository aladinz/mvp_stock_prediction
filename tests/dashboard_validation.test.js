const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

test("validation submits locally, renders checklist, and invalidates results on edits", async () => {
  const elements = new Map();
  const fields = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      textContent: "", innerHTML: "", disabled: false, handlers: {},
      addEventListener(name, callback) { this.handlers[name] = callback; },
      reset() { this.resetCount = (this.resetCount || 0) + 1; },
      elements: { namedItem(name) {
        if (!fields.has(name)) fields.set(name, { name, value: "" });
        return fields.get(name);
      } },
    });
    return elements.get(id);
  } };
  let request;
  const candidate = { ticker: "TEST", market: { snapshot_id: "abc", as_of: "2026-01-01", vix: 18 },
    metadata: { sector: "Technology", earnings_date: "2099-01-01" },
    decision: { setup: { entry_midpoint: 100, stop: 95, target_2: 110 },
      pattern_hint: { pattern: "Breakout", reason: "Prior high exceeded." } } };
  const context = vm.createContext({
    document, activeCandidate: candidate,
    FormData: class { get(name) { return ({ side: "LONG", entry: "100", account_equity: "1000" })[name] || ""; } },
    v3Text: value => String(value).replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
    opportunityJSON: async (url, options) => {
      if (url.startsWith("./api/validation-breadth")) return {
        percent: 64.125, usable: true, covered: 500, total: 503,
        as_of: "2026-01-01", holdings_date: "2025-12-31",
      };
      request = { url, payload: JSON.parse(options.body) };
      return { ticker: "TEST", as_of: "2026-01-01", completed_filters: 1, total_filters: 10,
        overall_score: null, confluence_score: null, strengths: [], risks: ["<missing>"],
        hard_blockers: [], missing_inputs: [], filters: [
          { name: "Market", status: "UNAVAILABLE", points: null, maximum: 20, reason: "<missing>" },
        ] };
    },
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "validation.js"), "utf8"), context);
  context.updateTradeValidationCandidate(candidate);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(document.getElementById("validateTradeButton").disabled, false);
  assert.equal(fields.get("sector_proxy").value, "XLK");
  assert.equal(fields.get("entry").value, "100");
  assert.equal(fields.get("stop").value, "95");
  assert.equal(fields.get("target").value, "110");
  assert.equal(fields.get("breadth_percent").value, "64.125");
  assert.equal(fields.get("earnings_state").value, "days");
  assert.ok(Number(fields.get("earnings_days").value) > 0);
  assert.match(document.getElementById("validationSuggestions").textContent, /Breakout.*Confirm/);
  const form = document.getElementById("validationForm");
  await form.handlers.submit({ preventDefault() {} });
  assert.equal(request.url, "./api/trade-validation");
  assert.equal(request.payload.inputs.entry, 100);
  assert.equal(request.payload.inputs.account_equity, 1000);
  assert.match(document.getElementById("validationResult").innerHTML, /No grade or decision/);
  assert.match(document.getElementById("validationResult").innerHTML, /&lt;missing&gt;/);
  form.handlers.input({ target: { name: "entry" } });
  assert.match(document.getElementById("validationResult").textContent, /Inputs changed/);
  form.handlers.input({ target: { name: "side", value: "SHORT" } });
  assert.equal(fields.get("stop").value, "");
  assert.equal(fields.get("target").value, "");
  context.clearTradeValidation();
  assert.equal(document.getElementById("validateTradeButton").disabled, true);
  assert.equal(form.resetCount, 2);
});

test("delayed breadth does not overwrite manual values or a different ticker", async () => {
  const fields = new Map(), elements = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      value: "", textContent: "", disabled: false, handlers: {},
      addEventListener(name, callback) { this.handlers[name] = callback; },
      reset() { for (const field of fields.values()) field.value = ""; },
      elements: { namedItem(name) {
        if (!fields.has(name)) fields.set(name, { name, value: "" });
        return fields.get(name);
      } },
    });
    return elements.get(id);
  } };
  let release;
  const data = new Promise(resolve => { release = resolve; });
  const context = vm.createContext({ document, activeCandidate: null, opportunityJSON: () => data });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "validation.js"), "utf8"), context);
  const market = { snapshot_id: "one", as_of: "2026-01-01", vix: 18 };
  context.updateTradeValidationCandidate({ ticker: "FIRST", market });
  context.updateTradeValidationCandidate({ ticker: "SECOND", market });
  const field = document.getElementById("validationForm").elements.namedItem("breadth_percent");
  field.value = "42";
  document.getElementById("validationForm").handlers.input({ target: field });
  release({ percent: 64, usable: true, covered: 500, total: 503, as_of: market.as_of, holdings_date: market.as_of });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(field.value, "42");
  assert.match(document.getElementById("validationCandidate").textContent, /SECOND/);
  assert.match(document.getElementById("validationBreadth").textContent, /500\/503/);
});
