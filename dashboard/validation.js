/* Validation inputs stay in memory and are submitted only to the local API. */
let validationCandidateKey = null;
let validationRequest = 0;
let validationPending = false;
const validationForm = document.getElementById("validationForm");
const validationResult = document.getElementById("validationResult");
const validationButton = document.getElementById("validateTradeButton");

function clearTradeValidation() {
  validationCandidateKey = null;
  validationRequest++;
  validationForm.reset();
  document.getElementById("validationCandidate").textContent = "Select or analyze a ticker first.";
  validationResult.textContent = "Enter the trade details to review the checklist.";
  validationButton.disabled = true;
}

function updateTradeValidationCandidate(candidate) {
  const key = `${candidate.ticker}:${candidate.market.snapshot_id}`;
  if (validationCandidateKey === key) return;
  validationCandidateKey = key;
  validationRequest++;
  validationForm.reset();
  document.getElementById("validationCandidate").textContent =
    `${candidate.ticker} · market snapshot ${candidate.market.as_of}`;
  validationResult.textContent = "Enter the trade details to review the checklist.";
  validationButton.disabled = validationPending;
}

validationForm.addEventListener("input", () => {
  validationRequest++;
  validationResult.textContent = "Inputs changed. Review the trade again for updated results.";
});

validationForm.addEventListener("submit", async event => {
  event.preventDefault();
  if (!activeCandidate || !validationCandidateKey || validationPending) return;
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
