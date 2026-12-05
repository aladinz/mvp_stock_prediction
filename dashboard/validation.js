/* Validation inputs stay in memory and are submitted only to the local API. */
let validationCandidateKey = null;
let validationRequest = 0;
let validationPending = false;
let breadthSnapshot = null;
let breadthPromise = null;
let breadthEdited = false;
let suggestedLevels = null;
let suggestedEarningsDate = null;
let earningsEdited = false;
const validationForm = document.getElementById("validationForm");
const validationResult = document.getElementById("validationResult");
const validationButton = document.getElementById("validateTradeButton");
const breadthStatus = document.getElementById("validationBreadth");
const breadthButton = document.getElementById("refreshValidationBreadth");
const validationField = name => validationForm.elements.namedItem(name);
const sectorProxies = {
  "Technology": "XLK", "Healthcare": "XLV", "Financial Services": "XLF",
  "Financials": "XLF", "Industrials": "XLI", "Energy": "XLE",
  "Consumer Cyclical": "XLY", "Consumer Discretionary": "XLY",
  "Consumer Defensive": "XLP", "Consumer Staples": "XLP", "Utilities": "XLU",
  "Real Estate": "XLRE", "Communication Services": "XLC", "Basic Materials": "XLB",
  "Materials": "XLB",
};

function earningsDaysFromToday(date) {
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const eventDate = Date.parse(`${date}T00:00:00Z`);
  const days = (eventDate - today) / 86400000;
  return Number.isInteger(days) && days >= 0 ? days : null;
}

async function loadValidationBreadth(candidate, key, retry = false) {
  const snapshot = candidate.market.snapshot_id;
  if (retry || breadthSnapshot !== snapshot || !breadthPromise) {
    breadthSnapshot = snapshot;
    breadthPromise = opportunityJSON(`./api/validation-breadth?market_snapshot=${encodeURIComponent(snapshot)}`);
  }
  const pending = breadthPromise;
  breadthStatus.textContent = "Loading S&P 500 proxy breadth from IVV holdings and Yahoo prices; this may take a few minutes…";
  breadthButton.disabled = true;
  try {
    const result = await pending;
    if (key !== validationCandidateKey) return;
    const pct = result.percent == null ? "Unavailable" : `${result.percent.toFixed(2)}%`;
    breadthStatus.textContent = `IVV equity-holdings breadth: ${pct} (${result.covered}/${result.total} stocks; prices ${result.as_of}, holdings ${result.holdings_date}). ` +
      (result.usable ? "Estimate based on available stocks; not total US market breadth." : `${result.reason} Enter a verified value manually.`);
    if (result.usable && !breadthEdited) {
      validationField("breadth_percent").value = String(result.percent);
      validationRequest++;
      validationResult.textContent = "Breadth updated. Review the trade for current results.";
    }
    if (!result.usable && breadthPromise === pending) breadthPromise = null;
  } catch (error) {
    if (breadthPromise === pending) breadthPromise = null;
    if (key !== validationCandidateKey) return;
    breadthStatus.textContent = `Breadth unavailable: ${error.message}. Enter a verified value manually or retry.`;
  } finally {
    if (key === validationCandidateKey) breadthButton.disabled = false;
  }
}

function clearTradeValidation() {
  validationCandidateKey = null;
  validationRequest++;
  validationForm.reset();
  breadthEdited = false;
  suggestedLevels = null;
  suggestedEarningsDate = null;
  earningsEdited = false;
  document.getElementById("validationCandidate").textContent = "Select or analyze a ticker first.";
  document.getElementById("validationSuggestions").textContent = "Select a ticker for available suggestions.";
  breadthStatus.textContent = "S&P 500 proxy breadth will load after a ticker is selected.";
  breadthButton.disabled = true;
  validationResult.textContent = "Enter the trade details to review the checklist.";
  validationButton.disabled = true;
}

function updateTradeValidationCandidate(candidate) {
  const key = `${candidate.ticker}:${candidate.market.snapshot_id}`;
  if (validationCandidateKey === key) return;
  validationCandidateKey = key;
  validationRequest++;
  validationForm.reset();
  breadthEdited = false;
  suggestedLevels = null;
  suggestedEarningsDate = null;
  earningsEdited = false;
  document.getElementById("validationCandidate").textContent =
    `${candidate.ticker} · market snapshot ${candidate.market.as_of}`;
  const proxy = Object.values(sectorProxies).includes(candidate.ticker) || candidate.ticker === "SMH" ?
    candidate.ticker : sectorProxies[candidate.metadata?.sector];
  if (proxy) validationField("sector_proxy").value = proxy;
  const setup = candidate.decision?.setup;
  if (setup && [setup.entry_midpoint, setup.stop, setup.target_2].every(value => Number.isFinite(value) && value > 0)) {
    validationField("side").value = "LONG";
    suggestedLevels = { entry: setup.entry_midpoint, stop: setup.stop, target: setup.target_2 };
    for (const [field, value] of Object.entries(suggestedLevels)) validationField(field).value = String(value);
  }
  const date = candidate.metadata?.earnings_date;
  let earningsNote = "Yahoo earnings date unavailable or in the past; verify independently.";
  if (typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    const days = earningsDaysFromToday(date);
    if (days !== null) {
      validationField("earnings_state").value = "days";
      validationField("earnings_days").value = String(days);
      suggestedEarningsDate = date;
      earningsNote = `Yahoo-reported earnings ${date} (${days} calendar days); verify independently.`;
    }
  }
  const hint = candidate.decision?.pattern_hint;
  const patternNote = hint?.pattern ? `Pattern suggestion: ${hint.pattern}. ${hint.reason} Confirm it in the form.` :
    "No supported heuristic chart pattern detected; select one after review.";
  document.getElementById("validationSuggestions").textContent =
    `Yahoo VIX ${Number.isFinite(candidate.market.vix) ? candidate.market.vix.toFixed(2) : "unavailable"}; threshold 22 is editable. ` +
    `${proxy ? `Proxy ${proxy} preselected; check its relevance.` : "Sector proxy unavailable; choose one."} ` +
    `${setup && suggestedLevels ? "Long entry, stop and target 2 are illustrative ATR levels." : "No automatic long setup available."} ` +
    `${patternNote} ${earningsNote}`;
  validationResult.textContent = "Enter the trade details to review the checklist.";
  validationButton.disabled = validationPending;
  loadValidationBreadth(candidate, key);
}

validationForm.addEventListener("input", event => {
  if (event.target.name === "breadth_percent") breadthEdited = true;
  if (event.target.name === "earnings_state" || event.target.name === "earnings_days") earningsEdited = true;
  if (event.target.name === "earnings_state" && event.target.value !== "days") {
    validationField("earnings_days").value = "";
  }
  if (event.target.name === "side" && event.target.value !== "LONG" && suggestedLevels) {
    for (const [field, value] of Object.entries(suggestedLevels)) {
      if (validationField(field).value === String(value)) validationField(field).value = "";
    }
    suggestedLevels = null;
  }
  validationRequest++;
  validationResult.textContent = "Inputs changed. Review the trade again for updated results.";
});

breadthButton.addEventListener("click", () => {
  if (activeCandidate && validationCandidateKey) loadValidationBreadth(activeCandidate, validationCandidateKey, true);
});

validationForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!activeCandidate || !validationCandidateKey || validationPending) return;
  if (suggestedEarningsDate && !earningsEdited) {
    const days = earningsDaysFromToday(suggestedEarningsDate);
    validationField("earnings_state").value = days === null ? "" : "days";
    validationField("earnings_days").value = days === null ? "" : String(days);
  }
  const requestId = ++validationRequest;
  const form = new FormData(validationForm);
  const value = name => form.get(name) || null;
  const number = name => value(name) === null ? null : Number(value(name));
  const boolean = name => value(name) === null ? null : value(name) === "true";
  const inputs = {
    side: value("side"), sector_proxy: value("sector_proxy"), pattern: value("pattern"),
    catalyst_confirmed: boolean("catalyst_confirmed"), structure_confirmed: boolean("structure_confirmed"),
    earnings_state: value("earnings_state"), earnings_days: number("earnings_days"),
    breadth_percent: number("breadth_percent"), vix_threshold: number("vix_threshold"),
    entry: number("entry"), stop: number("stop"), target: number("target"),
    exit: number("exit"), shares: number("shares"), account_equity: number("account_equity"),
  };
  validationPending = true;
  validationButton.disabled = true;
  validationResult.textContent = "Fetching synchronized price histories and checking the trade…";
  try {
    const result = await opportunityJSON("./api/trade-validation", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker: activeCandidate.ticker,
        market_snapshot: activeCandidate.market.snapshot_id, inputs }),
    });
    if (requestId !== validationRequest) return;
    const summary = result.overall_score === null ?
      `Incomplete · ${result.completed_filters}/${result.total_filters} filters scored · No grade or decision` :
      `${result.recommendation} · ${result.overall_score}/100 · Grade ${result.grade} · ${result.raw_score}/135 raw points`;
    const lines = [
      result.confluence_score === null ? "Confluence unavailable." :
        `Technical confluence: ${result.confluence_score}/100 (heuristic; not a calibrated probability).`,
      `Strengths: ${result.strengths.join(", ") || "None identified"}.`,
      `Risks or missing data: ${result.risks.join(", ") || "None identified"}.`,
      result.hard_blockers.length ? `Hard blockers: ${result.hard_blockers.join(", ")}.` : "",
      result.missing_inputs.length ? `Still required: ${result.missing_inputs.join(", ")}.` : "",
      `Prices as of ${result.as_of}; latest daily bars may be incomplete. Results are review labels, not advice or orders.`,
    ].filter(Boolean);
    validationResult.innerHTML = `<div class="insight-header"><strong class="insight-title">${v3Text(summary)}</strong></div>` +
      lines.map(line => `<div class="insight-note">${v3Text(line)}</div>`).join("") +
      `<div class="validation-results">${result.filters.map(item =>
        `<div class="validation-filter"><strong>${v3Text(item.name)}</strong>` +
        `<span class="validation-filter__status validation-filter__status--${item.status.toLowerCase()}">` +
        `${v3Text(item.status)} · ${item.points === null ? "—" : item.points}/${item.maximum}</span>` +
        `<span class="validation-filter__reason">${v3Text(item.reason)}</span></div>`).join("")}</div>`;
  } catch (error) {
    if (requestId === validationRequest) validationResult.textContent = `Trade validation unavailable: ${error.message}`;
  } finally {
    validationPending = false;
    validationButton.disabled = !validationCandidateKey;
  }
});
