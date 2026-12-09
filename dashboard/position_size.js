/* Local risk-based sizing for long stock swing trades. */
const positionForm = document.getElementById("positionSizeForm");
const positionResult = document.getElementById("positionSizeResult");
const positionField = name => positionForm.elements.namedItem(name);
const positionMoney = value => new Intl.NumberFormat("en-US", {
  style: "currency", currency: "USD", minimumFractionDigits: 2, maximumFractionDigits: 2,
}).format(value);
const positionNumber = value => new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 2, minimumFractionDigits: 2,
}).format(value);

function calculatePositionSize(inputs) {
  const equity = Number(inputs.equity);
  const riskPercent = Number(inputs.risk_percent);
  const maxPositionPercent = Number(inputs.max_position_percent);
  const entry = Number(inputs.entry);
  const stop = Number(inputs.stop);
  const target = inputs.target === "" ? null : Number(inputs.target);
  const values = [equity, riskPercent, maxPositionPercent, entry, stop];
  if (values.some(value => !Number.isFinite(value) || value <= 0) ||
      riskPercent > 100 || maxPositionPercent > 100) {
    throw new Error("Enter positive equity, risk, position, entry, and stop values.");
  }
  if (stop >= entry) throw new Error("For a long position, the stop must be below the entry price.");
  if (target !== null && (!Number.isFinite(target) || target <= entry)) {
    throw new Error("The target must be above the entry price.");
  }
  const riskPerShare = entry - stop;
  const riskBudget = equity * riskPercent / 100;
  const maxPositionValue = equity * maxPositionPercent / 100;
  const riskShares = Math.floor(riskBudget / riskPerShare);
  const capShares = Math.floor(maxPositionValue / entry);
  const shares = Math.max(0, Math.min(riskShares, capShares));
  const positionValue = shares * entry;
  const plannedRisk = shares * riskPerShare;
  return {
    shares,
    positionValue,
    plannedRisk,
    riskBudget,
    maxPositionValue,
    accountPercent: shares ? positionValue / equity * 100 : 0,
    accountRiskPercent: shares ? plannedRisk / equity * 100 : 0,
    riskPerShare,
    limitedBy: riskShares <= capShares ? "risk budget" : "position-size cap",
    targetReward: target === null ? null : shares * (target - entry),
    rewardRisk: target === null ? null : (target - entry) / riskPerShare,
  };
}

function updatePositionCalculatorCandidate(candidate) {
  const setup = candidate?.decision?.setup;
  if (!setup) return;
  const entry = Number.isFinite(setup.entry_midpoint) ? setup.entry_midpoint :
    (setup.entry_low + setup.entry_high) / 2;
  if (Number.isFinite(entry) && entry > 0) positionField("entry").value = entry.toFixed(2);
  if (Number.isFinite(setup.stop) && setup.stop > 0) positionField("stop").value = setup.stop.toFixed(2);
  if (Number.isFinite(setup.target_1) && setup.target_1 > 0) positionField("target").value = setup.target_1.toFixed(2);
  positionResult.textContent = `${candidate.ticker} setup prices loaded. Review the sizing inputs, then calculate.`;
}

function renderPositionSize(result) {
  if (result.shares < 1) {
    positionResult.innerHTML =
      `<div class="position-alert position-alert--risk"><strong>No whole-share position fits the limits.</strong>` +
      `<span>Reduce the stop distance or raise the account/risk limits before proceeding.</span></div>`;
    return;
  }
  const target = result.targetReward === null ? "" :
    `<div class="position-metric"><span>Potential reward</span><strong class="signal--bullish">${positionMoney(result.targetReward)}</strong>` +
    `<small>${positionNumber(result.rewardRisk)}:1 target reward/risk</small></div>`;
  positionResult.innerHTML =
    `<div class="position-primary"><div><span>Calculated shares</span><strong>${result.shares.toLocaleString("en-US")}</strong></div>` +
    `<p>Limited by the ${v3Text(result.limitedBy)}</p></div>` +
    `<div class="position-grid">` +
    `<div class="position-metric"><span>Position value</span><strong>${positionMoney(result.positionValue)}</strong><small>${positionNumber(result.accountPercent)}% of account</small></div>` +
    `<div class="position-metric"><span>Planned stop risk</span><strong class="signal--bearish">${positionMoney(result.plannedRisk)}</strong><small>${positionNumber(result.accountRiskPercent)}% of account</small></div>` +
    `<div class="position-metric"><span>Risk per share</span><strong>${positionMoney(result.riskPerShare)}</strong><small>Entry to stop distance</small></div>` +
    `<div class="position-metric"><span>Risk budget</span><strong>${positionMoney(result.riskBudget)}</strong><small>${positionMoney(result.maxPositionValue)} position cap</small></div>` +
    target + `</div>`;
}

positionForm.addEventListener("submit", event => {
  event.preventDefault();
  try {
    renderPositionSize(calculatePositionSize(Object.fromEntries(new FormData(positionForm).entries())));
  } catch (error) {
    positionResult.innerHTML =
      `<div class="position-alert position-alert--risk"><strong>Check the sizing inputs.</strong><span>${v3Text(error.message)}</span></div>`;
  }
});

