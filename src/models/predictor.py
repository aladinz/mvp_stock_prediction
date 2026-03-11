"""
Prediction generation module.

Takes the latest available row from each ticker's feature matrix, runs it
through the trained model, and writes a ranked CSV of next-day predictions.

Output columns
--------------
  date        – prediction date (today)
  ticker      – stock symbol
  prob_up     – model probability of an up day  [0, 1]
  direction   – "up" | "down"
  confidence  – distance from 0.5, scaled to [0, 1]
                (higher = model is more certain)
"""

import logging
from datetime import date
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)


class Predictor:
    """Generate next-day directional predictions for a universe of equities."""

    def __init__(
        self,
        model,
        feature_cols: list[str],
        predictions_path: str,
    ) -> None:
        self.model = model
        self.feature_cols = feature_cols
        self.predictions_path = Path(predictions_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def predict_latest(
        self, features: dict[str, pd.DataFrame]
    ) -> pd.DataFrame:
        """Score the most recent observation for every ticker.

        Tickers with missing feature values are skipped gracefully.
        Results are sorted by descending confidence so the top long/short
        candidates appear first.
        """
        records: list[dict] = []

        for ticker, df in features.items():
            if df.empty:
                continue

            # Use the most recent fully-populated row
            latest = df[self.feature_cols].iloc[-1:].dropna(axis=1)
            if latest.shape[1] != len(self.feature_cols):
                logger.warning("Skipping %s – incomplete features", ticker)
                continue

            prob_up: float = float(self.model.predict_proba(latest)[0, 1])
            direction = "up" if prob_up >= 0.5 else "down"

            records.append(
                {
                    "date": date.today().isoformat(),
                    "ticker": ticker,
                    "prob_up": round(prob_up, 4),
                    "direction": direction,
                    # Confidence: 0 = completely uncertain, 1 = maximum certainty
                    "confidence": round(abs(prob_up - 0.5) * 2, 4),
                }
            )

        preds = pd.DataFrame(records)
        if not preds.empty:
            preds.sort_values("confidence", ascending=False, inplace=True)

        logger.info("Generated %d predictions", len(preds))
        return preds

    def save_predictions(self, preds: pd.DataFrame) -> Path:
        """Persist daily predictions to a dated CSV file."""
        self.predictions_path.mkdir(parents=True, exist_ok=True)
        out_path = self.predictions_path / f"predictions_{date.today().isoformat()}.csv"
        preds.to_csv(out_path, index=False)
        logger.info("Predictions saved → %s", out_path)
        return out_path
