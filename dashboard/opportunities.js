/* Swing-ranking UI. All scores are heuristic, not calibrated forecasts. */
let opportunityMarket = null;
let opportunityRows = [];
let opportunityRun = null;
let opportunityRefreshRequested = false;
let activeCandidate = null;
let candidateAnalysisInProgress = false;

const opportunityEl = id => document.getElementById(id);
const opportunityPercent = value => value == null ? "Unavailable" : `${(value * 100).toFixed(2)}%`;
const opportunityNumber = value => value == null ? "Unavailable" : Number(value).toFixed(1);
const opportunityToneClass = (value, label = "") => {
  const text = String(value).toLowerCase();
  if (label.toLowerCase().includes("vix")) {
    if (text.includes("low")) return "vix--low";
    if (text.includes("medium")) return "vix--medium";
    if (text.includes("high")) return "vix--high";
  }
  if (/\bbearish\b|\bunderperformer\b|\bnegative\b|\brisk[- ]?off\b|\bdown\b|\bno edge\b/.test(text)) return "signal--bearish";
  if (/\bbullish\b|\boutperformer\b|\bpositive\b|\brisk[- ]?on\b|\bup\b/.test(text)) return "signal--bullish";
  if (/\bneutral\b|\bmixed\b|\bmedium conviction\b|\bwatch\b|\bno ranked\b|\bunranked\b|\bunavailable\b/.test(text)) return "signal--neutral";
  return "";
};
const opportunityTone = value => {
  const tone = opportunityToneClass(value);
  return tone ? ` class="${tone}"` : "";
};

async function opportunityJSON(url, options) {
  const response = await fetch(url, options);
  if (response.headers && !response.headers.get("content-type")?.includes("application/json")) {
    throw new Error(`Dashboard API unavailable (${response.status}); restart with python start_dashboard.py.`);
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

function requestCandidate(ticker, horizon, marketSnapshot) {
  const task = forecastQueue.then(() => opportunityJSON("./api/opportunity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ticker, horizon, market_snapshot: marketSnapshot }),
  }));
  forecastQueue = task.catch(() => {});
  return task;
}

function renderMarket(market) {
  const rules = Object.entries(market.rules)
    .map(([name, passed]) => `<span class="${passed ? "signal--bullish" : "signal--bearish"}">${passed ? "Yes" : "No"}: ${esc(name)}</span>`).join(" · ");
  const regimeTone = opportunityToneClass(market.regime);
  const vixLabel = market.vix < 20 ? "Low" : market.vix < 30 ? "Medium" : "High";
  opportunityEl("marketRegime").innerHTML =
    `<span class="${regimeTone}">${esc(market.regime)}</span> · rule agreement ${opportunityPercent(market.rule_agreement)} · ` +
    `VIX <span class="${opportunityToneClass(vixLabel, "VIX")}">${opportunityNumber(market.vix)} · ${vixLabel}</span> · ` +
    `data ${esc(market.as_of)} · calculated ${esc(market.computed_at)}. ${rules}`;
}

function renderOpportunities() {
  const ranked = opportunityRows.filter(row => row.trade_score)
    .sort((a, b) => b.trade_score.score - a.trade_score.score || a.ticker.localeCompare(b.ticker));
  const ranks = new Map(ranked.map((row, index) => [row.ticker, index + 1]));
  opportunityEl("topOpportunities").innerHTML = ranked.length ? ranked.slice(0, 5).map(row =>
    `<tr><td>${ranks.get(row.ticker)}</td><td>${esc(row.ticker)}</td>` +
    `<td>${opportunityNumber(row.trade_score.score)}</td><td>${opportunityNumber(row.factors.trend_score)}</td>` +
    `<td><span${opportunityTone(row.factors.relative_strength)}>${esc(row.factors.relative_strength)}</span></td>` +
    `<td><span${opportunityTone(row.sentiment.sentiment)}>${esc(row.sentiment.sentiment)}</span></td>` +
    `<td><span${opportunityTone(row.market.regime)}>${esc(row.market.regime)}</span></td></tr>`
  ).join("") : `<tr><td colspan="7">No ranked candidates available.</td></tr>`;

  const sort = opportunityEl("rankingSort").value;
  const rows = [...opportunityRows].sort((a, b) => {
    if (sort === "ticker") return a.ticker.localeCompare(b.ticker);
    if (!a.trade_score || !b.trade_score) {
      return Number(Boolean(b.trade_score)) - Number(Boolean(a.trade_score)) || a.ticker.localeCompare(b.ticker);
    }
    const field = row => sort === "trend" ? row.factors.trend_score :
      sort === "relative" ? (row.factors.rs_spy + row.factors.rs_qqq) / 2 : row.trade_score.score;
    return field(b) - field(a) || a.ticker.localeCompare(b.ticker);
  });
  opportunityEl("rankingBody").innerHTML = rows.length ? rows.map(row => {
    const score = row.trade_score;
    if (!row.factors) return `<tr><td>–</td><td>${esc(row.ticker)}</td><td colspan="7">Unranked: ${esc(row.error)}</td></tr>`;
    const sentiment = row.sentiment.error ? `Unavailable: ${row.sentiment.error}` :
      `${row.sentiment.sentiment} (${opportunityNumber(row.sentiment.score)})`;
    return `<tr><td>${ranks.get(row.ticker) || "–"}</td><td><button class="btn btn--ghost" type="button" data-candidate="${esc(row.ticker)}">${esc(row.ticker)}</button></td>` +
      `<td>${score ? opportunityNumber(score.score) : "Unranked"}</td><td>${esc(score ? score.classification : "Unavailable")}</td>` +
      `<td>${opportunityNumber(row.factors.trend_score)}</td><td>${opportunityPercent(row.factors.rs_spy)}</td>` +
      `<td>${opportunityPercent(row.factors.rs_qqq)}</td><td><span${opportunityTone(sentiment)}>${esc(sentiment)}</span></td>` +
      `<td><span${opportunityTone(row.market.regime)}>${esc(row.market.regime)}</span></td></tr>`;
  }).join("") : `<tr><td colspan="9">No candidates available.</td></tr>`;
  opportunityEl("rankingBody").querySelectorAll("[data-candidate]").forEach(button => {
    button.addEventListener("click", () => {
      activeCandidate = opportunityRows.find(row => row.ticker === button.dataset.candidate);
      renderCandidate(activeCandidate);
    });
  });
  renderV3Opportunities(opportunityRows, opportunityMarket);
}

function renderCandidate(row) {
  const f = row.factors;
  const score = row.trade_score;
  const news = row.sentiment;
  const contributors = Object.entries(f.trend_contributors)
    .map(([name, passed]) => `${passed ? "Yes" : "No"}: ${name}`).join(" · ");
  opportunityEl("candidateDetails").innerHTML =
    `<div class="insight-header"><strong class="insight-title">${v3Text(row.ticker)} · ${v3Text(row.horizon)} trading days</strong>` +
    `<span class="insight-meta">Data: ${v3Text(row.as_of)} · Calculated: ${v3Text(row.recorded_at)} · Market: ${v3Text(row.market.regime)}</span></div>` +
    insightGrid([
      insightItem("Trade score", score ? `${opportunityNumber(score.score)} / 100 · ${score.classification}` : "Unranked"),
      insightItem("Trend", `${opportunityNumber(f.trend_score)} / 100`),
      insightItem("Relative strength", f.relative_strength, `SPY ${opportunityPercent(f.rs_spy)} · QQQ ${opportunityPercent(f.rs_qqq)}`),
      insightItem("RSI 14", opportunityNumber(f.rsi14)),
      insightItem("ATR 14", `${opportunityNumber(f.atr14)} (${opportunityPercent(f.atr_fraction)})`),
      insightItem("Volume ratio", opportunityNumber(f.volume_ratio)),
      insightItem("EMA 20 / 50 / 200", `${opportunityNumber(f.ema20)} / ${opportunityNumber(f.ema50)} / ${opportunityNumber(f.ema200)}`),
      insightItem("52-week high distance", opportunityPercent(f.distance_52w_high)),
      insightItem("Gap", opportunityPercent(f.gap)),
      insightItem("Model up score", opportunityPercent(row.model_score)),
      insightItem("ATR multiplier", score ? score.risk_multiplier.toFixed(3) : "Unavailable"),
      insightItem("Headline sentiment", news.error ? `Unavailable: ${news.error}` : `${news.sentiment} (${opportunityNumber(news.score)})`,
        news.error ? null : `News count: ${news.headline_count} · Trend: ${news.trend} · Latest: ${news.latest_published}`),
    ]) +
    `<div class="insight-note">Trend contributors: ${v3Text(contributors)}</div>` +
    (row.metadata.warning ? `<div class="insight-note">Metadata: ${v3Text(row.metadata.warning)}</div>` : "");
  renderV3Candidate(row);
  updateTradeValidationCandidate(row);
}

async function loadOpportunityHistory() {
  try {
    const data = await opportunityJSON("./api/opportunity-history");
    const summary = data.summary;
    opportunityEl("opportunityPerformanceStatus").textContent =
      `${summary.samples} completed scored snapshots across all horizons; outcomes overlap and are not portfolio returns.`;
    const metrics = [
      ["Profit Factor", opportunityNumber(summary.profit_factor)],
      ["Average Gain", opportunityPercent(summary.average_gain)], ["Average Loss", opportunityPercent(summary.average_loss)],
      ["Expected Value", opportunityPercent(summary.expected_value)], ["Win Rate", opportunityPercent(summary.win_rate)],
      ["Sharpe Ratio", "Unavailable"], ["Max Drawdown", "Unavailable"],
      ["Average Holding Period", summary.average_holding_period == null ? "Unavailable" : `${opportunityNumber(summary.average_holding_period)} sessions`],
    ];
    opportunityEl("opportunityMetrics").innerHTML = metrics.map(([label, value]) =>
      `<div class="metric-card"><div class="metric-card__label">${esc(label)}</div><div class="metric-card__value">${esc(value)}</div></div>`
    ).join("");
    const groupText = (label, rows, key) => `${label}: ` + (rows.length ? rows.map(row =>
      `${row[key]}: ${row.samples} samples, mean ${opportunityPercent(row.average_return)}, wins ${opportunityPercent(row.win_rate)}`
    ).join("; ") : "No completed scored snapshots");
    const setups = rows => rows.length ? rows.map(row => `${row.ticker} ${opportunityPercent(row.net_return)}`).join(", ") : "None";
    opportunityEl("opportunityGroups").textContent = [
      groupText("Sector", summary.sectors, "sector"), groupText("Regime", summary.regimes, "regime"),
      groupText("Score group (empirical)", summary.score_buckets, "classification"),
      `Best: ${setups(summary.best)}. Worst: ${setups(summary.worst)}.`
    ].join(" | ");
    opportunityEl("missedOpportunities").textContent = summary.missed.length ? summary.missed.map(row =>
      `${row.ticker}: score ${opportunityNumber(row.score)}, ${opportunityPercent(row.net_return)} (${row.outcome_status})`
    ).join(" · ") : "No high-score snapshots marked missed.";
    opportunityEl("opportunityHistoryStatus").textContent = `Showing ${data.rows.length} of ${data.total} snapshots; export includes all.`;
    opportunityEl("opportunityHistoryBody").innerHTML = data.rows.length ? data.rows.map(row =>
      `<tr><td>${esc(row.recorded_at)}</td><td>${esc(row.ticker)}</td><td>${row.horizon}</td>` +
      `<td>${opportunityNumber(row.score)}</td><td>${opportunityNumber(row.trend_score)}</td>` +
      `<td>${opportunityPercent(row.rs_spy)}</td><td>${opportunityPercent(row.rs_qqq)}</td>` +
      `<td><span${opportunityTone(row.regime)}>${esc(row.regime)}</span></td><td>${esc(row.sector || "Unknown")}</td>` +
      `<td>${opportunityNumber(row.sentiment)}</td><td>${opportunityPercent(row.model_score)}</td>` +
      `<td>${esc(row.outcome_status)}</td><td>${opportunityPercent(row.net_return)}</td>` +
      `<td><select aria-label="Action for ${esc(row.ticker)} snapshot ${row.id}" data-snapshot-action="${row.id}">` +
      ["undecided", "entered", "missed"].map(action => `<option value="${action}"${row.action === action ? " selected" : ""}>${action}</option>`).join("") +
      `</select></td></tr>`
    ).join("") : `<tr><td colspan="14">No snapshots recorded yet.</td></tr>`;
    renderJournalActions();
  } catch (error) {
    opportunityEl("opportunityPerformanceStatus").textContent = `Could not load outcomes: ${error.message}`;
    opportunityEl("opportunityHistoryStatus").textContent = `Could not load history: ${error.message}`;
    opportunityEl("missedOpportunities").textContent = `Could not load missed opportunities: ${error.message}`;
  }
}

async function updateOpportunityWatchlist() {
  if (opportunityRun) {
    opportunityRefreshRequested = true;
    opportunityMarket = null;
    opportunityRows = [];
    clearV3Candidate("Refresh queued; waiting for the current ticker.");
    clearMarketIntelligence();
    watchlistTickers = null;
    state.watchlistPredictions = [];
    clearCardForecast("Refresh queued; waiting for the current request.");
    renderWatchlistForecasts();
    renderPredictionsTable();
    renderOpportunities();
    opportunityEl("opportunityStatus").textContent = "Refresh queued; waiting for the current ticker.";
    return;
  }
  opportunityRun = (async () => {
    opportunityMarket = null;
    opportunityRows = [];
    clearV3Candidate("Calculating current watchlist data.");
    clearMarketIntelligence();
    state.watchlistPredictions = [];
    watchlistTickers = null;
    watchlistErrors = {};
    clearCardForecast("Calculating current watchlist forecasts.");
    setWatchlistStatus("Calculating current watchlist forecasts.");
    recentSentiment = {};
    renderWatchlistForecasts();
    renderPredictionsTable();
    renderSentimentHeatmap();
    renderOpportunities();
    opportunityEl("candidateDetails").textContent = "Select a watchlist ticker or analyze another without changing the saved list.";
    opportunityEl("marketRegime").textContent = "Loading SPY, QQQ and VIX…";
    opportunityEl("opportunityStatus").textContent = "Loading market and watchlist…";
    try {
      const [market, list] = await Promise.all([
        opportunityJSON("./api/market-regime"), opportunityJSON("./api/watchlist")
      ]);
      if (opportunityRefreshRequested) return;
      opportunityMarket = market;
      watchlistTickers = list.tickers;
      if (!watchlistTickers.includes(selectedTicker)) selectedTicker = null;
      clearV3Candidate("Select a watchlist ticker or analyze another without changing the saved list.");
      renderMarket(market);
      loadMarketIntelligence(market);
      renderWatchlistForecasts();
      renderPredictionsTable();
      renderHeatmap();
      renderSentimentTable();
      renderSentimentHeatmap();
      for (const ticker of list.tickers) {
        if (opportunityRefreshRequested) break;
        opportunityEl("opportunityStatus").textContent = `Calculating ${ticker} (${opportunityRows.length + 1}/${list.tickers.length})…`;
        try {
          const row = await requestCandidate(ticker, Number(opportunityEl("rankingHorizon").value), market.snapshot_id);
          if (opportunityRefreshRequested) break;
          if (row.ticker !== ticker) throw new Error(`Unexpected ticker returned for ${ticker}.`);
          opportunityRows.push(row);
          updateWatchlistForecast(row.forecast);
          recentSentiment[ticker] = row.sentiment.error ? { error: row.sentiment.error } : { data: row.sentiment };
          renderSentimentHeatmap();
        } catch (error) {
          if (opportunityRefreshRequested) break;
          opportunityRows.push({ ticker, error: error.message, trade_score: null });
          watchlistErrors[ticker] = error.message;
          if (selectedTicker === ticker) clearCardForecast(`Could not forecast ${ticker}: ${error.message}`);
          recentSentiment[ticker] = { error: error.message };
          renderSentimentHeatmap();
        }
        renderOpportunities();
      }
      if (!opportunityRefreshRequested) {
        const failures = opportunityRows.filter(row => !row.trade_score).length;
        opportunityEl("opportunityStatus").textContent =
          `Finished: ${opportunityRows.length - failures} ranked, ${failures} unranked.`;
        showWatchlistResult();
        opportunityEl("sentimentStatus").textContent = "Watchlist news checked as part of ranking. Select a ticker for details.";
        if (!activeCandidate && !candidateAnalysisInProgress) {
          const ranked = opportunityRows.filter(row => row.trade_score)
            .sort((a, b) => b.trade_score.score - a.trade_score.score || a.ticker.localeCompare(b.ticker));
          const candidate = ranked[0] || opportunityRows.find(row => row.factors);
          if (candidate) {
            activeCandidate = candidate;
            renderCandidate(candidate);
          }
        }
        await Promise.all([loadOpportunityHistory(), loadEvaluationHistory()]);
      }
    } catch (error) {
      opportunityEl("marketRegime").textContent = `Market data unavailable: ${error.message}`;
      opportunityEl("opportunityStatus").textContent = `Could not calculate rankings: ${error.message}`;
      opportunityEl("marketHealth").textContent = `Market health unavailable: ${error.message}`;
      opportunityEl("sectorLeadership").textContent = `Sector proxies unavailable: ${error.message}`;
      clearV3Candidate(`Market data unavailable: ${error.message}`);
      clearCardForecast(`Watchlist unavailable: ${error.message}`);
      setWatchlistStatus(`Watchlist unavailable: ${error.message}`);
      opportunityEl("sentimentStatus").textContent = `Watchlist unavailable: ${error.message}`;
    }
  })();
  try {
    await opportunityRun;
  } finally {
    opportunityRun = null;
    if (opportunityRefreshRequested) {
      opportunityRefreshRequested = false;
      updateOpportunityWatchlist();
    }
  }
}

opportunityEl("rankingSort").addEventListener("change", renderOpportunities);
opportunityEl("rankingHorizon").addEventListener("change", updateOpportunityWatchlist);
opportunityEl("candidateForm").addEventListener("submit", async event => {
  event.preventDefault();
  if (!opportunityMarket) {
    clearV3Candidate("Market snapshot unavailable; refresh first.");
    return;
  }
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  candidateAnalysisInProgress = true;
  clearV3Candidate("Calculating ticker analysis…");
  try {
    const candidate = await requestCandidate(opportunityEl("candidateTicker").value.trim(),
      Number(opportunityEl("rankingHorizon").value), opportunityMarket.snapshot_id);
    if (!opportunityMarket || candidate.market.snapshot_id !== opportunityMarket.snapshot_id) {
      throw new Error("Market snapshot changed; analyze the ticker again.");
    }
    activeCandidate = candidate;
    renderCandidate(candidate);
    const index = opportunityRows.findIndex(row => row.ticker === candidate.ticker);
    if (index >= 0) {
      opportunityRows[index] = candidate;
      updateWatchlistForecast(candidate.forecast);
      recentSentiment[candidate.ticker] = candidate.sentiment.error ?
        { error: candidate.sentiment.error } : { data: candidate.sentiment };
      renderSentimentHeatmap();
      renderOpportunities();
    }
    await Promise.all([loadOpportunityHistory(), loadEvaluationHistory()]);
  } catch (error) {
    clearV3Candidate(`Ticker analysis failed: ${error.message}`);
  } finally {
    candidateAnalysisInProgress = false;
    button.disabled = false;
  }
});

loadOpportunityHistory();
loadPortfolio();
updateOpportunityWatchlist();
