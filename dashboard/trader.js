/* Informational trader workflow; holdings never leave the local server. */
let marketIntelligence = null;
let editingHoldingId = null;
let portfolioRequest = 0;

const v3El = id => document.getElementById(id);
const v3Pct = value => value == null ? "Unavailable" : `${(value * 100).toFixed(2)}%`;
const v3Num = (value, places = 2) => value == null ? "Unavailable" : Number(value).toFixed(places);
const v3Text = value => esc(value == null ? "Unavailable" : String(value));

function clearV3Candidate(message) {
  activeCandidate = null;
  for (const id of ["candidateDetails", "predictionOutlook", "tradeSetup", "scoreExplanation", "decisionSummary", "coachInsight"]) {
    v3El(id).textContent = message;
  }
  loadPortfolio(null);
}

function clearMarketIntelligence() {
  marketIntelligence = null;
  v3El("marketHealth").textContent = "Loading index and sector proxies…";
  v3El("sectorLeadership").textContent = "Loading sector proxies…";
}

function renderV3Opportunities(rows, market) {
  const ranked = rows.filter(row => row.trade_score)
    .sort((a, b) => b.trade_score.score - a.trade_score.score || a.ticker.localeCompare(b.ticker));
  const actions = ranked.filter(row => row.trade_score.score >= 65).slice(0, 5)
    .map(row => `Review ${row.ticker}: ${row.trade_score.classification}, score ${v3Num(row.trade_score.score, 1)}.`);
  if (!actions.length) actions.push("No medium- or high-conviction watchlist candidates are currently ranked.");
  if (rows.some(row => row.factors && row.factors.relative_strength === "Underperformer")) {
    actions.push("Review relative-strength weakness before acting.");
  }
  if (rows.some(row => !row.trade_score)) actions.push("Some tickers are unranked; review their missing inputs.");
  if (market) actions.push(`Market regime: ${market.regime}; treat it as context, not a score component.`);
  v3El("actionList").innerHTML = `<ul>${actions.map(item => `<li>${v3Text(item)}</li>`).join("")}</ul>`;
  v3El("v3Heatmap").innerHTML = rows.map(row => {
    const classification = row.trade_score && row.trade_score.classification;
    const cls = classification === "High Conviction" ? "up" : classification === "Medium Conviction" ? "neutral" :
      classification === "No Edge" ? "down" : classification === "Weak Edge" ? "weak" : "unknown";
    return `<button type="button" class="heat-tile heat-tile--${cls}" data-v3-ticker="${v3Text(row.ticker)}">` +
      `<span class="heat-tile__ticker">${v3Text(row.ticker)}</span>` +
      `<span class="heat-tile__prob">${row.trade_score ? v3Num(row.trade_score.score, 1) : "–"}</span>` +
      `<span class="heat-tile__sig">${v3Text(classification || "Unranked")}</span></button>`;
  }).join("");
  v3El("v3Heatmap").querySelectorAll("[data-v3-ticker]").forEach(button => button.addEventListener("click", () => {
    const row = rows.find(item => item.ticker === button.dataset.v3Ticker);
    if (row && row.factors) {
      activeCandidate = row;
      renderCandidate(row);
    }
  }));
}

async function loadMarketIntelligence(market) {
  clearMarketIntelligence();
  try {
    const data = await opportunityJSON(`./api/market-health?market_snapshot=${encodeURIComponent(market.snapshot_id)}`);
    if (!opportunityMarket || opportunityMarket.snapshot_id !== market.snapshot_id) return;
    marketIntelligence = data;
    const index = symbol => data.indexes[symbol].error ? `${symbol}: unavailable` :
      `${symbol}: ${data.indexes[symbol].above_ema50 ? "above" : "below"} 50 EMA`;
    v3El("marketHealth").textContent =
      `Health proxy: ${data.health_score == null ? "Unavailable" : data.health_score + " / 100"} · ` +
      `${["SPY", "QQQ", "IWM"].map(index).join(" · ")} · VIX ${v3Num(data.vix)} · ` +
      `Market breadth: unavailable · Advance/decline: unavailable · Data ${data.as_of}`;
    v3El("sectorLeadership").innerHTML = `<div class="table-wrap"><table class="table"><thead><tr>` +
      `<th>Sector</th><th>Proxy</th><th>Score</th><th>Excess vs SPY</th><th>Leadership</th></tr></thead><tbody>` +
      data.sectors.map(row => `<tr><td>${v3Text(row.sector)}</td><td>${v3Text(row.symbols.join(", "))}</td>` +
        `<td>${v3Num(row.score, 1)}</td><td>${v3Pct(row.excess_return)}</td>` +
        `<td>${v3Text(row.error || row.leadership)}</td></tr>`).join("") + `</tbody></table></div>`;
    if (activeCandidate) renderV3Candidate(activeCandidate);
  } catch (error) {
    if (opportunityMarket && opportunityMarket.snapshot_id !== market.snapshot_id) return;
    v3El("marketHealth").textContent = `Market health unavailable: ${error.message}`;
    v3El("sectorLeadership").textContent = `Sector proxies unavailable: ${error.message}`;
  }
}

function sectorForCandidate(sector) {
  const aliases = { "Consumer Cyclical": "Consumer", "Consumer Defensive": "Consumer",
    "Financial Services": "Financials", "Basic Materials": "Materials" };
  const name = aliases[sector] || sector;
  return marketIntelligence && marketIntelligence.sectors.find(row => row.sector === name);
}

function renderV3Candidate(candidate) {
  const decision = candidate.decision;
  if (!decision) return;
  v3El("predictionOutlook").innerHTML = decision.outlooks.map(row =>
    `<span style="display:inline-block;margin:4px 14px 4px 0">${row.trading_days}-day: up ${v3Pct(row.prob_up)} ` +
    `(score distance ${v3Pct(row.score_distance)})</span>`).join("") +
    `<p>${v3Text(decision.horizon_agreement)}</p>`;
  const setup = decision.setup;
  const earningsDate = candidate.metadata.earnings_date;
  const daysToEarnings = earningsDate ? Math.round((Date.parse(`${earningsDate}T00:00:00Z`) -
    Date.parse(`${candidate.recorded_at.slice(0, 10)}T00:00:00Z`)) / 86400000) : null;
  const earnings = daysToEarnings != null && Number.isFinite(daysToEarnings) && daysToEarnings >= 0 ?
    `${earningsDate} (${daysToEarnings} calendar days)` : "Unavailable";
  v3El("tradeSetup").innerHTML = !setup ? "Unavailable: ATR-derived levels are not positive." :
    `<strong>${v3Text(candidate.ticker)}</strong> · ${setup.horizon}-session reference horizon<br>` +
    `Entry: ${v3Num(setup.entry_low)} – ${v3Num(setup.entry_high)} · Stop: ${v3Num(setup.stop)}<br>` +
    `Target 1: ${v3Num(setup.target_1)} · Target 2: ${v3Num(setup.target_2)}<br>` +
    `Reward/risk from midpoint: ${v3Num(setup.reward_risk_1, 1)}:1 / ${v3Num(setup.reward_risk_2, 1)}:1 · Earnings date: ${v3Text(earnings)}`;
  const explanation = decision.explanation;
  if (!explanation) {
    v3El("scoreExplanation").textContent = "Unranked: required score inputs are unavailable.";
  } else {
    const labels = { trend: ["Trend", 40], relative_strength: ["Relative strength", 25],
      model: ["ML forecast", 20], volume: ["Volume", 10], sentiment: ["Sentiment", 5] };
    v3El("scoreExplanation").innerHTML = Object.entries(labels).map(([key, [label, max]]) =>
      `${label}: ${v3Num(explanation.contributions[key])} / ${max}`).join(" · ") +
      `<br>Before ATR risk: ${v3Num(explanation.before_risk)} · ATR adjustment: ${v3Num(explanation.risk_adjustment)} ` +
      `(× ${v3Num(explanation.risk_multiplier, 3)}) · Final: ${v3Num(explanation.score)} / 100`;
  }
  const sector = sectorForCandidate(candidate.metadata.sector);
  const sectorText = sector ? (sector.error || sector.leadership) : "Unavailable";
  const score = candidate.trade_score;
  v3El("decisionSummary").textContent =
    `${candidate.ticker} · Score: ${score ? v3Num(score.score, 1) + " / 100, " + score.classification : "Unranked"} · ` +
    `Regime: ${candidate.market.regime} (context only) · Sector: ${candidate.metadata.sector || "Unknown"} (${sectorText}) · ` +
    `Relative strength: ${candidate.factors.relative_strength} · ATR/close: ${v3Pct(candidate.factors.atr_fraction)} · ` +
    `${score && score.score >= 65 ? "Review candidate and risks" : "Review inputs; no candidate designation"} · ` +
    `Horizon: ${candidate.horizon} sessions.`;
  const coach = candidate.coach;
  v3El("coachInsight").textContent = !coach || !coach.available ?
    `Insufficient comparable completed snapshots (${coach ? coach.samples : 0}; at least 20 required). ` +
      `Matches use the same horizon, regime and score group.` :
    `${coach.samples} matching prior snapshots · Win rate ${v3Pct(coach.win_rate)} · ` +
      `Average gain ${v3Pct(coach.average_gain)} · Average loss ${v3Pct(coach.average_loss)}. ` +
      `Same horizon, regime and score group; results are observational, not calibrated confidence. ` +
      (coach.best_regime ? `Best regime: ${coach.best_regime.regime}; worst: ${coach.worst_regime.regime}, by mean outcome with at least 20 snapshots per regime.` :
        `Best/worst regime unavailable; at least two regimes need 20 snapshots each.`);
  loadPortfolio(candidate);
}

function renderJournalActions() {
  v3El("opportunityHistoryBody").querySelectorAll("[data-snapshot-action]").forEach(select =>
    select.addEventListener("change", async () => {
      select.disabled = true;
      try {
        await opportunityJSON("./api/opportunity-action", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ snapshot_id: Number(select.dataset.snapshotAction), action: select.value }),
        });
        await loadOpportunityHistory();
      } catch (error) {
        v3El("opportunityHistoryStatus").textContent = `Could not update action: ${error.message}`;
        select.disabled = false;
      }
    }));
}

async function loadPortfolio(candidate = activeCandidate) {
  const request = ++portfolioRequest;
  const query = candidate ? `?ticker=${encodeURIComponent(candidate.ticker)}&sector=${encodeURIComponent(candidate.metadata.sector || "")}` : "";
  try {
    const data = await opportunityJSON(`./api/portfolio${query}`);
    if (request !== portfolioRequest) return;
    const c = data.context;
    const group = rows => rows.length ? rows.map(row => `${row.name}: ${v3Pct(row.fraction)} (${row.level})`).join("; ") : "None";
    const correlation = c.correlations.length ? c.correlations.map(row =>
      `${row.left}/${row.right}: ${v3Num(row.correlation)} (${row.samples} days through ${row.as_of})`).join("; ") : "None identified from available local data";
    const overlap = c.etf_overlaps.length ? c.etf_overlaps.map(row =>
      `${row.left}/${row.right}: ${row.constituents.join(", ")}`).join("; ") : "None identified from supplied constituents";
    const candidateContext = candidate ?
      `Candidate ${candidate.ticker}: ${c.candidate_held ? "already held; " : ""}` +
      `${c.candidate_sector_exposure ? "existing sector exposure " + c.candidate_sector_exposure.level : "sector exposure unknown or not held"}` +
      `${c.candidate_etf_overlap.length ? "; present in supplied ETF constituents: " + c.candidate_etf_overlap.join(", ") : ""}. ` +
      `Diversification impact cannot be quantified without a proposed allocation.` : "";
    v3El("portfolioStatus").textContent = `${data.holdings.length} locally stored holdings. No broker connection.`;
    v3El("portfolioSummary").textContent =
      `Manual sector exposure: ${group(c.sectors)}. Industry: ${group(c.industries)}. ` +
      `Duplicate tickers: ${c.duplicates.join(", ") || "None"}. ETF overlap: ${overlap}. ` +
      `High positive correlations: ${correlation}. Missing local prices: ${c.price_data_unavailable.join(", ") || "None"}. ` +
      `Unassessable pairs: ${c.correlation_unavailable.length ? c.correlation_unavailable.map(row => `${row.left}/${row.right} (${row.reason})`).join("; ") : "None"}. ` +
      `ETF constituent coverage may be incomplete. ${candidateContext}`;
    v3El("holdingsBody").innerHTML = data.holdings.map(row =>
      `<tr><td>${v3Text(row.ticker)}</td><td>${v3Num(row.shares)}</td><td>${v3Num(row.market_value)}</td>` +
      `<td>${v3Num(row.cost_basis)}</td><td>${v3Text(row.account_type)}</td><td>${v3Text(row.asset_class)}</td>` +
      `<td>${v3Text(row.sector || "Unknown")}</td><td>${v3Text(row.industry || "Unknown")}</td><td>${v3Text(row.date_added)}</td>` +
      `<td><button class="btn btn--ghost" type="button" data-edit-holding="${v3Text(row.id)}">Edit</button> ` +
      `<button class="btn btn--ghost" type="button" data-delete-holding="${v3Text(row.id)}">Delete</button></td></tr>`
    ).join("") || `<tr><td colspan="10">No holdings entered.</td></tr>`;
    v3El("holdingsBody").querySelectorAll("[data-edit-holding]").forEach(button => button.addEventListener("click", () => {
      const row = data.holdings.find(item => item.id === button.dataset.editHolding);
      editingHoldingId = row.id;
      for (const [id, value] of Object.entries({
        holdingTicker: row.ticker, holdingShares: row.shares, holdingValue: row.market_value,
        holdingCost: row.cost_basis == null ? "" : row.cost_basis, holdingAccount: row.account_type,
        holdingClass: row.asset_class, holdingSector: row.sector, holdingIndustry: row.industry,
        holdingDate: row.date_added, holdingConstituents: row.underlyings.join(", "),
      })) v3El(id).value = value;
      v3El("portfolioStatus").textContent = `Editing ${row.ticker}. Save changes or clear the form.`;
      v3El("holdingForm").querySelector("button").textContent = "Save holding";
    }));
    v3El("holdingsBody").querySelectorAll("[data-delete-holding]").forEach(button => button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await opportunityJSON("./api/portfolio", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ operation: "delete", id: button.dataset.deleteHolding }) });
        if (editingHoldingId === button.dataset.deleteHolding) resetHoldingForm();
        await loadPortfolio();
      } catch (error) {
        v3El("portfolioStatus").textContent = `Could not delete holding: ${error.message}`;
        button.disabled = false;
      }
    }));
  } catch (error) {
    if (request !== portfolioRequest) return;
    v3El("portfolioStatus").textContent = `Portfolio unavailable: ${error.message}`;
  }
}

function resetHoldingForm() {
  editingHoldingId = null;
  v3El("holdingForm").reset();
  v3El("holdingDate").value = new Date().toLocaleDateString("en-CA");
  v3El("holdingForm").querySelector("button").textContent = "Add holding";
}

v3El("holdingForm").addEventListener("submit", async event => {
  event.preventDefault();
  const holding = {
    ticker: v3El("holdingTicker").value, shares: Number(v3El("holdingShares").value),
    market_value: Number(v3El("holdingValue").value),
    cost_basis: v3El("holdingCost").value === "" ? null : Number(v3El("holdingCost").value),
    account_type: v3El("holdingAccount").value, asset_class: v3El("holdingClass").value,
    sector: v3El("holdingSector").value, industry: v3El("holdingIndustry").value,
    date_added: v3El("holdingDate").value,
    underlyings: v3El("holdingConstituents").value.split(",").map(value => value.trim()).filter(Boolean),
  };
  if (editingHoldingId) holding.id = editingHoldingId;
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  try {
    await opportunityJSON("./api/portfolio", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ operation: "save", holding }) });
    resetHoldingForm();
    await loadPortfolio();
  } catch (error) {
    v3El("portfolioStatus").textContent = `Could not save holding: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});
v3El("cancelHoldingEdit").addEventListener("click", resetHoldingForm);
v3El("holdingDate").value = new Date().toLocaleDateString("en-CA");
