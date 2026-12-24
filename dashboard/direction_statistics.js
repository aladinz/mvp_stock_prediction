/* Close-to-close historical frequencies, independent of model forecasts. */
let directionRequestId = 0;
const directionForm = document.getElementById("directionForm");
const directionTicker = document.getElementById("directionTicker");
const directionPeriod = document.getElementById("directionPeriod");
const directionResult = document.getElementById("directionResult");

async function syncPredictionOutlook(ticker, requestId) {
  if (typeof opportunityJSON !== "function" || typeof requestCandidate !== "function"
      || typeof renderCandidate !== "function") return;
  try {
    if (!opportunityMarket) opportunityMarket = await opportunityJSON("./api/market-regime");
    if (requestId !== directionRequestId) return;
    const horizonSelect = document.getElementById("rankingHorizon");
    const horizon = Number(horizonSelect?.value || 5);
    const candidate = await requestCandidate(ticker, horizon, opportunityMarket.snapshot_id);
    if (requestId !== directionRequestId) return;
    activeCandidate = candidate;
    renderCandidate(candidate, false);
  } catch (error) {
    if (requestId === directionRequestId) {
      document.getElementById("predictionOutlook").textContent =
        `Prediction outlook unavailable: ${error.message}`;
    }
  }
}

async function loadDirectionStatistics() {
  const ticker = directionTicker.value.trim().toUpperCase();
  if (!ticker) {
    directionRequestId++;
    directionResult.textContent = "Enter a ticker to view direction statistics.";
    return;
  }
  const requestId = ++directionRequestId;
  const query = new URLSearchParams({ ticker, period: directionPeriod.value });
  directionResult.textContent = `Loading historical prices for ${ticker}…`;
  try {
    const response = await fetch("./api/direction-statistics?" + query, { cache: "no-store" });
    if (!response.headers.get("content-type")?.includes("application/json")) {
      throw new Error("Dashboard API unavailable; restart with python start_dashboard.py.");
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
    if (requestId !== directionRequestId) return;
    const pct = value => value == null ? "Unavailable (no days)" : `${value.toFixed(2)}%`;
    directionResult.innerHTML =
      `<div class="insight-header"><strong class="insight-title">${v3Text(data.ticker)}</strong>` +
      `<span class="insight-meta">${data.sessions} of ${data.period} trading days · latest completed close ${v3Text(data.as_of)}</span></div>` +
      insightGrid([
        insightItem("UP rate", pct(data.up_rate), null, data.up_rate == null ? "signal--neutral" : "signal--bullish"),
        insightItem("DOWN rate", pct(data.down_rate), null, data.down_rate == null ? "signal--neutral" : "signal--bearish"),
        insightItem("Average UP move", pct(data.average_up_move), null, data.average_up_move == null ? "signal--neutral" : "signal--bullish"),
        insightItem("Average DOWN move", pct(data.average_down_move), null, data.average_down_move == null ? "signal--neutral" : "signal--bearish"),
      ]) +
      `<div class="insight-note">Historical direction probability: UP ${pct(data.up_rate)} · DOWN ${pct(data.down_rate)}. ` +
      `${data.flat_count} unchanged day(s) are included in the total. Past frequencies do not predict or guarantee future results.</div>`;
    syncPredictionOutlook(ticker, requestId);
  } catch (error) {
    if (requestId === directionRequestId) directionResult.textContent = `Direction statistics unavailable: ${error.message}`;
  }
}

function selectDirectionTicker(ticker) {
  directionTicker.value = ticker;
  loadDirectionStatistics();
}

directionForm.addEventListener("submit", event => {
  event.preventDefault();
  return loadDirectionStatistics();
});
directionTicker.addEventListener("input", () => {
  directionRequestId++;
  directionResult.textContent = "Submit the ticker to view direction statistics.";
});
directionPeriod.addEventListener("change", loadDirectionStatistics);
