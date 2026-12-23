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
const earningsReported = document.getElementById("validationEarningsReported");
const earningsManual = document.getElementById("validationEarningsManual");
const validationField = name => validationForm.elements.namedItem(name);
const roundPrice = value => Number((Math.round((value + Number.EPSILON) * 100) / 100).toFixed(2));
const validationText = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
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

function updateReportedEarnings(days) {
  earningsReported.hidden = days === null;
  earningsReported.disabled = days === null;
  earningsReported.textContent = days === null ? "Reported earnings" : `${days} days · Yahoo reported`;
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
      (result.excluded_unlisted?.length ? `Excluded unlisted holdings: ${result.excluded_unlisted.join(", ")}. ` : "") +
      (result.usable ? "Estimate based on available stocks; not total US market breadth." : `${result.reason} Enter a verified value manually.`);
    if (result.usable && !breadthEdited) {
      validationField("breadth_percent").value = result.percent.toFixed(2);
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
  updateReportedEarnings(null);
  earningsManual.hidden = true;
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
  updateReportedEarnings(null);
  earningsManual.hidden = true;
  breadthEdited = false;
  suggestedLevels = null;
  suggestedEarningsDate = null;
  earningsEdited = false;
  document.getElementById("validationCandidate").textContent =
    `${candidate.ticker} · market snapshot ${candidate.market.as_of}`;
  const proxy = candidate.metadata?.sector_proxy ||
    (Object.values(sectorProxies).includes(candidate.ticker) || candidate.ticker === "SMH" ?
      candidate.ticker : sectorProxies[candidate.metadata?.sector]);
  if (proxy) validationField("sector_proxy").value = proxy;
  const setup = candidate.decision?.setup;
  if (setup && [setup.entry_midpoint, setup.stop, setup.target_2].every(value => Number.isFinite(value) && value > 0)) {
    validationField("side").value = "LONG";
    suggestedLevels = {
      entry: roundPrice(setup.entry_midpoint),
      stop: roundPrice(setup.stop),
      target: roundPrice(setup.target_2),
    };
    for (const [field, value] of Object.entries(suggestedLevels)) validationField(field).value = String(value);
  }
  const date = candidate.metadata?.earnings_date;
  let earningsNote = "Yahoo earnings date unavailable or in the past; verify independently.";
  if (typeof date === "string" && /^\d{4}-\d{2}-\d{2}$/.test(date)) {
    const days = earningsDaysFromToday(date);
    if (days !== null) {
      updateReportedEarnings(days);
      validationField("earnings_state").value = "days";
      validationField("earnings_days").value = String(days);
      suggestedEarningsDate = date;
      earningsNote = `Yahoo-reported earnings ${date} (${days} calendar days); verify independently.`;
    }
  }
  const hint = candidate.decision?.pattern_hint;
  const patternNote = hint?.pattern ? `Pattern suggestion: ${hint.pattern}. ${hint.reason} Confirm it in the form.` :
    "No supported heuristic chart pattern detected; select one after review.";
  const vix = Number.isFinite(candidate.market.vix) ? candidate.market.vix : null;
  const vixTone = vix == null ? "" : vix < 20 ? "vix--low" : vix < 30 ? "vix--medium" : "vix--high";
  const suggestions =
    `Yahoo VIX ${vix == null ? "unavailable" : vix.toFixed(2)}; threshold 22 is editable. ` +
    `${proxy ? `Proxy ${proxy} preselected; check its relevance.` : "Sector proxy unavailable; choose one."} ` +
    `${setup && suggestedLevels ? "Long entry, stop and target 2 are illustrative ATR levels." : "No automatic long setup available."} ` +
    `${patternNote} ${earningsNote}`;
  document.getElementById("validationSuggestions").textContent = suggestions;
  document.getElementById("validationSuggestions").innerHTML = validationText(suggestions).replace(
    /^Yahoo VIX ([^;]+);/,
    `Yahoo VIX <span class="${vixTone}">$1</span>;`
  );
  validationResult.textContent = "Enter the trade details to review the checklist.";
  validationButton.disabled = validationPending;
  loadValidationBreadth(candidate, key);
}

validationForm.addEventListener("input", event => {
  if (event.target.name === "breadth_percent") breadthEdited = true;
  if (event.target.name === "earnings_state" || event.target.name === "earnings_days") earningsEdited = true;
  if (event.target.name === "earnings_state") {
    earningsManual.hidden = event.target.value !== "manual";
    if (event.target.value === "days" && suggestedEarningsDate) {
      const days = earningsDaysFromToday(suggestedEarningsDate);
      updateReportedEarnings(days);
      validationField("earnings_days").value = days === null ? "" : String(days);
      earningsEdited = false;
    } else if (event.target.value !== "manual") {
      validationField("earnings_days").value = "";
    }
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
    updateReportedEarnings(days);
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
    earnings_state: value("earnings_state") === "manual" ? "days" : value("earnings_state"),
    earnings_days: number("earnings_days"),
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
    validationResult.innerHTML = renderValidationResult(result);
  } catch (error) {
    if (requestId === validationRequest) validationResult.textContent = `Trade validation unavailable: ${error.message}`;
  } finally {
    validationPending = false;
    validationButton.disabled = !validationCandidateKey;
  }
});

function renderValidationResult(result) {
  const incomplete = result.overall_score === null;
  if (!incomplete && !["REJECT TRADE", "SAVE PENDING", "LOG OPEN TRADE"].includes(result.recommendation)) {
    throw new Error("Invalid trade decision returned.");
  }
  const verdict = incomplete ? "Incomplete" : result.recommendation === "REJECT TRADE" ? "Rejected" :
    result.recommendation === "SAVE PENDING" ? "Pending review" : "Review to log";
  const recommendation = incomplete ? "NO DECISION" : result.recommendation;
  const tone = incomplete ? "incomplete" : result.recommendation === "REJECT TRADE" ? "reject" :
    result.recommendation === "SAVE PENDING" ? "pending" : "review";
  const metric = (label, value, detail) =>
    `<div class="validation-metric"><span>${v3Text(label)}</span><strong>${v3Text(value)}</strong>` +
    `<small>${v3Text(detail)}</small></div>`;
  const items = (names, empty) => names.length ? `<ol>${names.map(name => {
    const filter = result.filters.find(item => item.name === name);
    return `<li><strong>${v3Text(name)}</strong>${filter ? `<span>${v3Text(filter.reason)}</span>` : ""}</li>`;
  }).join("")}</ol>` : `<p>${v3Text(empty)}</p>`;
  const missing = result.missing_inputs.length ? `Still required: ${result.missing_inputs.join(", ")}.` : "";
  const blockers = result.hard_blockers.length ? `Hard blockers: ${result.hard_blockers.join(", ")}.` : "";
  const detail = incomplete ? "Complete the missing inputs before a grade or decision can be issued." :
    "Rule-based review only. No order is placed and nothing is logged.";
  return `<div class="validation-report">` +
    `<div class="validation-report__heading"><div><span class="analysis-kicker">10-filter checklist</span>` +
    `<h3>Checklist Validation &amp; Score</h3></div><span>${result.completed_filters}/${result.total_filters} filters scored</span></div>` +
    `<div class="validation-results">${result.filters.map(item => {
      const status = ["PASS", "WARN", "FAIL", "UNAVAILABLE"].includes(item.status) ? item.status.toLowerCase() : "unavailable";
      return `<div class="validation-filter"><strong>${v3Text(item.name)}</strong>` +
        `<span class="validation-filter__status validation-filter__status--${status}">` +
        `${v3Text(item.status)} · ${item.points === null ? "—" : v3Text(item.points)}/${v3Text(item.maximum)}</span>` +
        `<span class="validation-filter__reason">${v3Text(item.reason)}</span></div>`;
    }).join("")}</div>` +
    `<section class="validation-verdict validation-verdict--${tone}" aria-label="Institutional trade verdict">` +
    `<div class="validation-verdict__heading"><div><span class="analysis-kicker">Decision overview</span>` +
    `<h3>Institutional Trade Verdict</h3></div><span class="validation-verdict__badge validation-verdict__badge--${tone}">${v3Text(verdict)}</span></div>` +
    `<div class="validation-metrics">` +
    metric("Overall score", incomplete ? "—" : `${result.overall_score} / 100`, incomplete ? "Ungraded" : `${result.raw_score} / 135 raw points`) +
    metric("Letter grade", result.grade ?? "—", incomplete ? "Incomplete review" : "Rule-based grade") +
    metric("Technical confluence", result.confluence_score === null ? "—" : `${result.confluence_score} / 100`, "Heuristic, not probability") +
    metric("Trade status", verdict, `${result.completed_filters} / ${result.total_filters} filters scored`) +
    `</div><div class="validation-findings"><div class="validation-findings__card validation-findings__card--strength"><h4>Top 3 strengths</h4>` +
    items(result.strengths, "No strengths identified.") + `</div><div class="validation-findings__card validation-findings__card--risk"><h4>Top 3 risks &amp; missing data</h4>` +
    items(result.risks, "No flagged risks.") + `</div></div>` +
    (blockers ? `<p class="validation-alert">${v3Text(blockers)}</p>` : "") +
    (missing ? `<p class="validation-alert">${v3Text(missing)}</p>` : "") +
    `<div class="validation-recommendation validation-recommendation--${tone}"><div><span>Trade decision engine</span>` +
    `<p>${v3Text(detail)}</p></div><strong>${v3Text(recommendation)}</strong></div>` +
    `<p class="validation-verdict__note">Prices as of ${v3Text(result.as_of)}; latest daily bars may be incomplete. Verify all inputs independently.</p>` +
    `</section></div>`;
}
