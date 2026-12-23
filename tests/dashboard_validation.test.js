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
    metadata: { sector: "Technology", industry: "Semiconductors", sector_proxy: "SMH", earnings_date: "2099-01-01" },
    decision: { setup: { entry_midpoint: 100.126, stop: 95.014, target_2: 110.235 },
      pattern_hint: { pattern: "Breakout", reason: "Prior high exceeded." } } };
  const context = vm.createContext({
    document, activeCandidate: candidate,
    FormData: class { get(name) { return fields.get(name)?.value || ({ account_equity: "1000" })[name] || ""; } },
    v3Text: value => String(value).replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
    opportunityJSON: async (url, options) => {
      if (url.startsWith("./api/validation-breadth")) return {
        percent: 64.125, usable: true, covered: 500, total: 503,
        as_of: "2026-01-01", holdings_date: "2025-12-31", excluded_unlisted: ["HOLX"],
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
  assert.equal(fields.get("sector_proxy").value, "SMH");
  assert.equal(fields.get("entry").value, "100.13");
  assert.equal(fields.get("stop").value, "95.01");
  assert.equal(fields.get("target").value, "110.24");
  assert.equal(fields.get("breadth_percent").value, "64.13");
  assert.match(document.getElementById("validationBreadth").textContent, /Excluded unlisted holdings: HOLX/);
  assert.equal(fields.get("earnings_state").value, "days");
  assert.ok(Number(fields.get("earnings_days").value) > 0);
  assert.match(document.getElementById("validationEarningsReported").textContent, /days · Yahoo reported/);
  assert.equal(document.getElementById("validationEarningsManual").hidden, true);
  assert.match(document.getElementById("validationSuggestions").textContent, /Breakout.*Confirm/);
  const form = document.getElementById("validationForm");
  await form.handlers.submit({ preventDefault() {} });
  assert.equal(request.url, "./api/trade-validation");
  assert.equal(request.payload.inputs.entry, 100.13);
  assert.equal(request.payload.inputs.account_equity, 1000);
  assert.match(document.getElementById("validationResult").innerHTML, /NO DECISION/);
  assert.match(document.getElementById("validationResult").innerHTML, /Institutional Trade Verdict/);
  assert.match(document.getElementById("validationResult").innerHTML, /Ungraded/);
  assert.match(document.getElementById("validationResult").innerHTML, /&lt;missing&gt;/);
  fields.get("earnings_state").value = "manual";
  form.handlers.input({ target: fields.get("earnings_state") });
  assert.equal(document.getElementById("validationEarningsManual").hidden, false);
  fields.get("earnings_days").value = "67";
  await form.handlers.submit({ preventDefault() {} });
  assert.equal(request.payload.inputs.earnings_state, "days");
  assert.equal(request.payload.inputs.earnings_days, 67);
  fields.get("earnings_state").value = "none";
  form.handlers.input({ target: fields.get("earnings_state") });
  assert.equal(document.getElementById("validationEarningsManual").hidden, true);
  assert.equal(fields.get("earnings_days").value, "");
  await form.handlers.submit({ preventDefault() {} });
  assert.equal(request.payload.inputs.earnings_state, "none");
  assert.equal(request.payload.inputs.earnings_days, null);
  form.handlers.input({ target: { name: "entry" } });
  assert.match(document.getElementById("validationResult").textContent, /Inputs changed/);
  form.handlers.input({ target: { name: "side", value: "SHORT" } });
  assert.equal(fields.get("stop").value, "");
  assert.equal(fields.get("target").value, "");
  context.clearTradeValidation();
  assert.equal(document.getElementById("validateTradeButton").disabled, true);
  assert.equal(form.resetCount, 2);
});

test("verdict shows actual grade, heuristic confluence, reasons and blockers", () => {
  const document = { getElementById: () => ({ addEventListener() {} }) };
  const context = vm.createContext({ document, v3Text: value => String(value).replaceAll("<", "&lt;").replaceAll(">", "&gt;") });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "dashboard", "validation.js"), "utf8"), context);
  const result = {
    overall_score: 47, raw_score: 63, grade: "F", confluence_score: 49,
    recommendation: "REJECT TRADE", completed_filters: 10, total_filters: 10, as_of: "2026-01-01",
    strengths: ["Trend"], risks: ["Stop"], hard_blockers: ["Invalid stop"], missing_inputs: [],
    filters: [
      { name: "Trend", status: "PASS", points: 15, maximum: 15, reason: "Uptrend" },
      { name: "Stop", status: "FAIL", points: 0, maximum: 10, reason: "<Invalid>" },
    ],
  };
  const html = context.renderValidationResult(result);
  assert.match(html, /Overall score.*47 \/ 100.*Letter grade.*F.*Technical confluence.*49 \/ 100/);
  assert.match(html, /Heuristic, not probability/);
  assert.match(html, /Top 3 strengths.*Trend.*Uptrend.*Top 3 risks.*Stop.*&lt;Invalid&gt;/);
  assert.match(html, /Hard blockers: Invalid stop/);
  assert.match(html, /REJECT TRADE/);
  assert.match(html, /No order is placed and nothing is logged/);
  assert.throws(() => context.renderValidationResult({ ...result, recommendation: "UNKNOWN" }), /Invalid trade decision/);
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
