const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

test("validation submits locally, renders checklist, and invalidates results on edits", async () => {
  const elements = new Map();
  const document = { getElementById(id) {
    if (!elements.has(id)) elements.set(id, {
      textContent: "", innerHTML: "", disabled: false, handlers: {},
      addEventListener(name, callback) { this.handlers[name] = callback; },
      reset() { this.resetCount = (this.resetCount || 0) + 1; },
    });
    return elements.get(id);
  } };
  let request;
  const candidate = { ticker: "TEST", market: { snapshot_id: "abc", as_of: "2026-01-01" } };
  const context = vm.createContext({
    document, activeCandidate: candidate,
    FormData: class { get(name) { return ({ side: "LONG", entry: "100", account_equity: "1000" })[name] || ""; } },
    v3Text: value => String(value).replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
    opportunityJSON: async (url, options) => {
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
  assert.equal(document.getElementById("validateTradeButton").disabled, false);
  const form = document.getElementById("validationForm");
  await form.handlers.submit({ preventDefault() {} });
  assert.equal(request.url, "./api/trade-validation");
  assert.equal(request.payload.inputs.entry, 100);
  assert.equal(request.payload.inputs.account_equity, 1000);
  assert.match(document.getElementById("validationResult").innerHTML, /No grade or decision/);
  assert.match(document.getElementById("validationResult").innerHTML, /&lt;missing&gt;/);
  form.handlers.input();
  assert.match(document.getElementById("validationResult").textContent, /Inputs changed/);
  context.clearTradeValidation();
  assert.equal(document.getElementById("validateTradeButton").disabled, true);
  assert.equal(form.resetCount, 2);
});
