/* Informational trader workflow. */
let marketIntelligence = null;

const v3El = id => document.getElementById(id);
const v3Pct = value => value == null ? "Unavailable" : `${(value * 100).toFixed(2)}%`;
const v3Num = (value, places = 2) => value == null ? "Unavailable" : Number(value).toFixed(places);
const v3Text = value => esc(value == null ? "Unavailable" : String(value));
const v3ToneClass = (value, label = "") => {
  const text = String(value).toLowerCase();
  const context = String(label).toLowerCase();
  if (context.includes("vix")) {
    if (text.includes("low")) return "vix--low";
    if (text.includes("medium")) return "vix--medium";
    if (text.includes("high")) return "vix--high";
  }
  if (/\bbearish\b|\bunderperformer\b|\bnegative\b|\brisk[- ]?off\b|\bdown\b|\bhigh risk\b|\breject\b|\bfail\b|\bloss\b|\bno edge\b/.test(text))
    return "signal--bearish";
  if (/\bbullish\b|\boutperformer\b|\bpositive\b|\brisk[- ]?on\b|\bup\b|\blow risk\b|\breview for entry\b|\bhigh conviction\b/.test(text))
    return "signal--bullish";
  if (/\bneutral\b|\bmixed\b|\bmoderate\b|\bmedium conviction\b|\bweak edge\b|\bwatch list\b|\bmonitor\b|\bpending\b|\bno ranked\b|\bunranked\b|\bunavailable\b/.test(text))
    return "signal--neutral";
  return "";
};
const insightItem = (label, value, detail = null, tone = null) =>
  `<div class="insight-item"><span class="insight-item__label">${v3Text(label)}</span>` +
  `<span class="insight-item__value ${tone || v3ToneClass(value, label)}">${v3Text(value)}</span>` +
  (detail == null ? "" : `<span class="insight-item__detail ${tone || v3ToneClass(detail, label)}">${v3Text(detail)}</span>`) + `</div>`;
const insightGrid = items => `<div class="insight-grid">${items.join("")}</div>`;

function earningsInfo(candidate) {
  const date = candidate.metadata.earnings_date;
  const days = date ? Math.round((Date.parse(`${date}T00:00:00Z`) -
    Date.parse(`${candidate.recorded_at.slice(0, 10)}T00:00:00Z`)) / 86400000) : null;
  if (days == null || !Number.isFinite(days) || days < 0) return { text: "Unavailable", risk: null };
  const risk = days <= 7 ? "High" : days <= 21 ? "Moderate" : "Low";
  return { text: `${date} (${days} calendar days from snapshot) · ${risk} earnings risk`, risk, days };
}

function volatilityRisk(fraction) {
  return fraction == null || !Number.isFinite(fraction) ? "Unavailable" :
    fraction <= 0.02 ? "Low" : fraction <= 0.05 ? "Moderate" : "High";
}

function reviewAction(score) {
  return score >= 65 ? "Review for entry" : score >= 55 ? "Watch list" : "Monitor";
}

function renderCoachInsight(candidate) {
  const factors = candidate.factors || {};
  const decision = candidate.decision || {};
  const coach = candidate.coach;
  const setup = decision.setup;
  const score = candidate.trade_score;
  const earnings = earningsInfo(candidate);
  const volatility = volatilityRisk(factors.atr_fraction);
  const strengths = [];
  const watchouts = [];
  if (factors.trend_score >= 60) strengths.push("Trend quality is supportive.");
  if (factors.relative_strength === "Outperformer") strengths.push("Relative strength is leading its benchmark set.");
  if (candidate.sentiment?.sentiment === "positive") strengths.push("Recent headline tone is positive.");
  if (score?.score >= 65) strengths.push("The setup score clears the review threshold.");
  if (decision.agreement_count >= 3) strengths.push(`${decision.agreement_count}/4 forecast horizons agree.`);
  if (factors.trend_score < 50) watchouts.push("Trend quality is below a constructive threshold.");
  if (factors.relative_strength === "Underperformer") watchouts.push("Relative strength is lagging SPY or QQQ.");
  if (candidate.sentiment?.sentiment === "negative") watchouts.push("Recent headline tone is negative.");
  if (candidate.sentiment?.error) watchouts.push("Sentiment is unavailable, so one scoring input is missing.");
  if (candidate.market?.regime && ["BEAR", "RISK OFF"].includes(String(candidate.market.regime).toUpperCase()))
    watchouts.push("The current market regime is defensive.");
  if (volatility === "High") watchouts.push("ATR implies elevated position and gap risk.");
  if (earnings.risk === "High") watchouts.push("Earnings risk is inside the next seven days.");
  if (earnings.risk === "Moderate") watchouts.push("Earnings risk falls inside the next three weeks.");
  if (!strengths.length) strengths.push("No strong positive setup factors are currently confirmed.");
  if (!watchouts.length) watchouts.push("No major heuristic warning is present; verify liquidity and the chart trigger.");

  const verdict = score ? reviewAction(score.score) : "Wait for complete inputs";
  const verdictTone = !score || score.score < 55 ? "bearish" : score.score < 65 ? "neutral" : "bullish";
  const plan = !score ? "Do not rank this setup until the missing inputs are available." :
    score.score < 55 ? "Keep this ticker on observation. Wait for stronger trend or relative-strength confirmation." :
    setup ? `Use ${v3Num(setup.entry_low)}–${v3Num(setup.entry_high)} as a reference trigger zone, ` +
      `${v3Num(setup.stop)} as the invalidation level, and ${v3Num(setup.target_1)} as the first review target. ` +
      "Confirm the pattern and volume before assigning risk." :
    "Wait for valid ATR-derived levels and confirm the chart trigger before planning a trade.";
  const history = coach?.available
    ? insightGrid([
        insightItem("Comparable outcomes", coach.samples),
        insightItem("Historical win rate", v3Pct(coach.win_rate)),
        insightItem("Average gain", v3Pct(coach.average_gain)),
        insightItem("Average loss", v3Pct(coach.average_loss)),
      ]) +
      `<div class="insight-note">Historical matches use the same horizon, regime and score group. Results can overlap and are not calibrated odds.</div>`
    : `<div class="coach-evidence"><div class="coach-evidence__head">` +
      `<strong>Evidence building</strong><span>${Number.isFinite(coach?.samples) ? coach.samples : 0} / 20 comparable outcomes</span></div>` +
      `<div class="coach-evidence__bar" aria-hidden="true"><span style="width:${Math.min(100, Math.max(0, (coach?.samples || 0) / 20 * 100))}%"></span></div>` +
      `<p>Use the live setup checks now. Historical coaching becomes available after 20 completed comparable outcomes.</p></div>`;

  v3El("coachInsight").innerHTML =
    `<div class="coach-verdict coach-verdict--${verdictTone}">` +
      `<div><span class="analysis-kicker">Swing setup coach</span><h3>${v3Text(candidate.ticker)} · ${v3Text(verdict)}</h3></div>` +
      `<strong>${score ? `${v3Num(score.score, 1)} / 100` : "Unranked"}</strong></div>` +
    insightGrid([
      insightItem("Setup quality", score ? `${score.classification} · ${v3Num(score.score, 1)}` : "Unranked"),
      insightItem("Market fit", candidate.market?.regime || "Unavailable"),
      insightItem("Horizon alignment", `${v3Text(decision.agreement_count || 0)}/4 ${v3Text(decision.agreement_direction || "mixed")}`),
      insightItem("Risk flag", `${volatility} volatility · ${earnings.risk || "Unknown"} earnings risk`),
    ]) +
    `<div class="coach-columns"><div class="coach-list coach-list--strength"><h4>What supports the setup</h4>` +
      `<ul>${strengths.map(item => `<li>${v3Text(item)}</li>`).join("")}</ul></div>` +
      `<div class="coach-list coach-list--risk"><h4>What needs attention</h4>` +
      `<ul>${watchouts.map(item => `<li>${v3Text(item)}</li>`).join("")}</ul></div></div>` +
    `<div class="coach-plan"><span>Next action</span><p>${v3Text(plan)}</p></div>` +
    `<div class="coach-history"><h4>Historical context</h4>${history}</div>` +
    `<p class="validation-verdict__note">Decision support, not a trade recommendation. Verify price, volume, earnings, and risk independently.</p>`;
}

function clearV3Candidate(message) {
  activeCandidate = null;
  clearTradeValidation();
  for (const id of ["candidateDetails", "predictionOutlook", "tradeSetup", "scoreExplanation", "decisionSummary", "coachInsight"]) {
    v3El(id).textContent = message;
  }
  if (typeof updatePositionCalculatorCandidate === "function") {
    document.getElementById("positionSizeResult").textContent = "Select a ticker or enter prices to calculate a position.";
  }
}

function clearMarketIntelligence() {
  marketIntelligence = null;
  v3El("marketHealth").textContent = "Loading index and sector proxies…";
  v3El("sectorLeadership").textContent = "Loading sector proxies…";
}

function renderV3Opportunities(rows, market) {
  const ranked = rows.filter(row => row.trade_score)
    .sort((a, b) => b.trade_score.score - a.trade_score.score || a.ticker.localeCompare(b.ticker));
  const actions = ranked.length ? [`Top opportunity: review ${ranked[0].ticker} (${v3Num(ranked[0].trade_score.score, 1)}).`] :
    ["No ranked watchlist opportunities are currently available."];
  const withAtr = ranked.filter(row => Number.isFinite(row.factors.atr_fraction));
  if (withAtr.length) {
    const riskiest = [...withAtr].sort((a, b) => b.factors.atr_fraction - a.factors.atr_fraction)[0];
    actions.push(`Top volatility risk: ${riskiest.ticker} ATR/close ${v3Pct(riskiest.factors.atr_fraction)}.`);
  }
  if (rows.some(row => row.factors && row.factors.relative_strength === "Underperformer")) {
    actions.push("Review relative-strength weakness before acting.");
  }
  if (rows.some(row => !row.trade_score)) actions.push("Some tickers are unranked; review their missing inputs.");
  if (market) actions.push(`Market regime: ${market.regime}; treat it as context, not a score component.`);
  const leader = marketIntelligence && marketIntelligence.sectors.find(row => row.score != null);
  if (leader) actions.push(`Leading sector proxy: ${leader.sector}, ${v3Pct(leader.excess_return)} versus SPY.`);
  v3El("actionList").innerHTML = `<ul>${actions.map(item =>
    `<li><span class="${v3ToneClass(item)}">${v3Text(item)}</span></li>`).join("")}</ul>`;
  v3El("bestSetups").innerHTML = ranked.length ? ranked.slice(0, 3).map((row, index) => {
    const reasons = [];
    if (row.factors.trend_score >= 60) reasons.push(`Trend score ${v3Num(row.factors.trend_score, 0)}/100`);
    if (row.factors.rs_spy > 0) reasons.push(`Outperforming SPY by ${v3Pct(row.factors.rs_spy)}`);
    const sector = sectorForCandidate(row.metadata.sector);
    if (sector && sector.leadership === "Leading") reasons.push(`${sector.sector} sector proxy leading`);
    if (!reasons.length) reasons.push("No positive trend or SPY relative-strength criteria met");
    return `<button type="button" class="desk-card" data-best-ticker="${v3Text(row.ticker)}">` +
      `<strong>${index + 1}. ${v3Text(row.ticker)} · ${v3Num(row.trade_score.score, 1)}</strong>` +
      `${reasons.map(reason => `<span>${v3Text(reason)}</span><br>`).join("")}` +
      `<strong>${reviewAction(row.trade_score.score)}</strong></button>`;
  }).join("") : "No ranked setups available.";
  v3El("bestSetups").querySelectorAll("[data-best-ticker]").forEach(button => button.addEventListener("click", () => {
    const row = rows.find(item => item.ticker === button.dataset.bestTicker);
    if (row) {
      activeCandidate = row;
      renderCandidate(row);
      v3El("tradeSetupHeading").focus();
    }
  }));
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
    const card = (name, value, cls) => `<div class="desk-card"><strong>${v3Text(name)}</strong><span class="${cls} ${v3ToneClass(value, name)}">${v3Text(value)}</span></div>`;
    const index = symbol => {
      const item = data.indexes[symbol];
      const label = item.error ? "Unavailable" : item.status || (item.above_ema50 ? "Bullish" : "Bearish");
      return card(symbol, label, label === "Bullish" ? "desk-good" : label === "Bearish" ? "desk-risk" : "desk-caution");
    };
    const vixLabel = data.vix < 20 ? "Low" : data.vix < 30 ? "Medium" : "High";
    const healthTone = data.health_score == null ? "desk-caution" :
      data.health_score >= 75 ? "desk-good" : data.health_score >= 50 ? "desk-caution" : "desk-risk";
    v3El("marketHealth").innerHTML = [
      ...["SPY", "QQQ", "IWM"].map(index),
      card("VIX", `${v3Num(data.vix)} · ${vixLabel}`, vixLabel === "Low" ? "desk-good vix--low" : vixLabel === "High" ? "desk-risk vix--high" : "desk-caution vix--medium"),
      card("Breadth / advance-decline", "Unavailable", "desk-caution"),
      card("Health proxy", data.health_score == null ? "Unavailable" : `${data.health_score} / 100`, healthTone),
      card("Data date", data.as_of, ""),
    ].join("");
    v3El("sectorLeadership").innerHTML = `<div class="table-wrap"><table class="table"><thead><tr>` +
      `<th>Sector</th><th>Proxy</th><th>Score</th><th>Excess vs SPY</th><th>Leadership</th></tr></thead><tbody>` +
      data.sectors.map(row => `<tr><td>${v3Text(row.sector)}</td><td>${v3Text(row.symbols.join(", "))}</td>` +
        `<td>${v3Num(row.score, 1)}</td><td>${v3Pct(row.excess_return)}</td>` +
        `<td>${v3Text(row.error || row.leadership)}</td></tr>`).join("") + `</tbody></table></div>`;
    renderV3Opportunities(opportunityRows, opportunityMarket);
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
  if (!decision || !Array.isArray(decision.outlooks) || !Number.isInteger(decision.agreement_count)) {
    for (const id of ["predictionOutlook", "tradeSetup", "scoreExplanation", "decisionSummary", "coachInsight"]) {
      v3El(id).textContent = "Decision data unavailable. Restart the dashboard server and analyze again.";
    }
    return;
  }
  const outlookCards = decision.outlooks.map((row, index) => {
    const previous = index ? decision.outlooks[index - 1].prob_up : null;
    const arrow = previous == null ? "•" : row.prob_up > previous ? "↑" : row.prob_up < previous ? "↓" : "→";
    return insightItem(`${row.trading_days}-day outlook`, `${arrow} ${v3Pct(row.prob_up)} up`,
      `Score distance ${v3Pct(row.score_distance)}`);
  });
  v3El("predictionOutlook").innerHTML = insightGrid(outlookCards) +
    `<div class="insight-note"><span class="${v3ToneClass(decision.agreement_direction)}">${v3Text(decision.horizon_agreement)}</span>` +
    ` · ${v3Text(decision.agreement_count)}/4 ${v3Text(decision.agreement_direction)} ` +
    `(${decision.agreement_count === 4 ? "strong" : decision.agreement_count === 3 ? "moderate" : "mixed"} agreement) · ` +
    `arrows compare up scores between horizons, not predicted prices.</div>`;
  const setup = decision.setup;
  if (typeof updatePositionCalculatorCandidate === "function") updatePositionCalculatorCandidate(candidate);
  const earnings = earningsInfo(candidate);
  const score = candidate.trade_score;
  v3El("tradeSetup").innerHTML =
    `<div class="insight-header"><strong class="insight-title">${v3Text(candidate.ticker)}</strong>` +
    `<span class="insight-meta">Price data: ${v3Text(candidate.as_of)}${setup ? ` · ${v3Text(setup.horizon)}-session reference horizon` : ""}</span></div>` +
    insightGrid([
      insightItem("Trade score", score ? `${v3Num(score.score, 1)} / 100 · ${score.classification}` : "Unranked"),
      insightItem("Trend", `${v3Num(candidate.factors.trend_score, 0)} / 100`),
      insightItem("Relative strength", candidate.factors.relative_strength),
      insightItem("Regime", candidate.market.regime),
    ]) +
    (!setup ? `<div class="insight-note">Unavailable: ATR-derived levels are not positive.</div>` :
      `<div class="analysis-content">${insightGrid([
        insightItem("Entry", `${v3Num(setup.entry_low)} – ${v3Num(setup.entry_high)}`),
        insightItem("Initial stop", v3Num(setup.stop)),
        insightItem("Target 1", v3Num(setup.target_1)),
        insightItem("Target 2", v3Num(setup.target_2)),
        insightItem("Reward/risk from midpoint", `${v3Num(setup.reward_risk_1, 1)}:1 / ${v3Num(setup.reward_risk_2, 1)}:1`),
        insightItem("20-session support / resistance", `${v3Num(candidate.factors.support_20)} / ${v3Num(candidate.factors.resistance_20)}`, "Context only"),
      ])}</div>`) +
    `<div class="insight-note">Earnings: ${v3Text(earnings.text)} · ATR volatility proxy: ${v3Text(volatilityRisk(candidate.factors.atr_fraction))} (${v3Pct(candidate.factors.atr_fraction)})</div>`;
  const explanation = decision.explanation;
  if (!explanation) {
    v3El("scoreExplanation").textContent = "Unranked: required score inputs are unavailable.";
  } else {
    const labels = { trend: ["Trend", 40], relative_strength: ["Relative strength", 25],
      model: ["ML forecast", 20], volume: ["Volume", 10], sentiment: ["Sentiment", 5] };
    const factors = Object.entries(labels).map(([key, [label, max]]) => {
      const value = explanation.contributions[key];
      const width = Math.max(0, Math.min(100, value / max * 100));
      return `<div class="insight-item"><span class="insight-item__label">${v3Text(label)}</span>` +
        `<span class="insight-item__value">${v3Num(value)} / ${max}</span>` +
        `<div class="insight-bar" aria-hidden="true"><span style="width:${width}%"></span></div></div>`;
    });
    v3El("scoreExplanation").innerHTML = insightGrid(factors) +
      `<div class="insight-note">Before ATR risk: ${v3Num(explanation.before_risk)} · ATR adjustment: ${v3Num(explanation.risk_adjustment)} ` +
      `(× ${v3Num(explanation.risk_multiplier, 3)}) · Final: ${v3Num(explanation.score)} / 100</div>`;
  }
  const sector = sectorForCandidate(candidate.metadata.sector);
  const sectorText = sector ? (sector.error || sector.leadership) : "Unavailable";
  const componentLabels = { trend: "Trend", relative_strength: "Relative strength", model: "ML forecast", volume: "Volume", sentiment: "Sentiment" };
  const components = score ? Object.entries(score.components).sort((a, b) => b[1] - a[1]) : [];
  const balanced = components.length && components[0][1] === components[components.length - 1][1];
  const strongest = !components.length ? "Unavailable" : balanced ? "Balanced" :
    components.filter(item => item[1] === components[0][1]).map(item => componentLabels[item[0]]).join(", ");
  const weakest = !components.length ? "Unavailable" : balanced ? "Balanced" :
    components.filter(item => item[1] === components[components.length - 1][1]).map(item => componentLabels[item[0]]).join(", ");
  v3El("decisionSummary").innerHTML =
    `<div class="insight-header"><strong class="insight-title">${v3Text(candidate.ticker)}</strong>` +
    `<span class="insight-meta">${v3Text(candidate.horizon)}-session reference horizon</span></div>` +
    insightGrid([
      insightItem("Action", score ? reviewAction(score.score) : "Unranked; review missing inputs"),
      insightItem("Score", score ? `${v3Num(score.score, 1)} / 100 · ${score.classification}` : "Unranked"),
      insightItem("Regime", candidate.market.regime, "Context only"),
      insightItem("Sector", `${candidate.metadata.sector || "Unknown"} (${sectorText})`),
      insightItem("Relative strength", candidate.factors.relative_strength),
      insightItem("Primary strength", strongest),
      insightItem("Primary weakness", weakest),
      insightItem("ATR volatility", volatilityRisk(candidate.factors.atr_fraction)),
      insightItem("Earnings", earnings.text),
    ]);
  renderCoachInsight(candidate);
}

v3El("quantResearch").addEventListener("toggle", () => {
  if (v3El("quantResearch").open) {
    renderAccuracyChart();
    renderGauge();
  }
});
