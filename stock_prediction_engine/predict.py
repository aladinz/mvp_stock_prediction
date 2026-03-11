"""
predict.py – Load saved model and score the latest available data.

Public API
----------
Predictor.predict_latest(ticker_dfs)  → pd.DataFrame
    Scores the most recent fully-populated row for each ticker and returns
    a confidence-ranked DataFrame with columns:

        ticker       – stock symbol
        date         – date of the observation used for prediction (T)
        pred_date    – next trading day being forecast (T+1) *label only*
        prob_up      – probability of an up day  [0, 1]
        direction    – "up" | "down"
        confidence   – |prob_up − 0.5| × 2   (0 = uncertain, 1 = certain)

Typical usage
-------------
    predictor = Predictor()
    preds = predictor.predict_latest(ticker_dfs)
    print(preds)

Script usage
------------
    python -m stock_prediction_engine.predict
"""

import logging
from datetime import date

import pandas as pd
from pandas.tseries.offsets import BDay   # one business day offset

from stock_prediction_engine import config
from stock_prediction_engine import feature_engineering as fe
from stock_prediction_engine.train_model import load_model

logger = logging.getLogger(__name__)


class Predictor:
    """Generate next-day directional predictions using a trained model."""

    def __init__(self, model=None) -> None:
        self._model = model

    @property
    def model(self):
        if self._model is None:
            self._model = load_model()
        return self._model

    # ── Public ────────────────────────────────────────────────────────────────

    def predict_latest(
        self, ticker_dfs: dict[str, pd.DataFrame]
    ) -> pd.DataFrame:
        """Score the most recent row for every ticker in *ticker_dfs*.

        Tickers with insufficient data for feature computation are skipped
        with a warning rather than raising an exception.
        """
        records: list[dict] = []

        # Derive feature column list from the model's booster
        expected_features: list[str] = self.model.feature_name_

        for ticker, raw_df in ticker_dfs.items():
            try:
                row = self._extract_latest_row(raw_df, expected_features)
            except ValueError as exc:
                logger.warning("Skipping %s – %s", ticker, exc)
                continue

            prob_up = float(self.model.predict_proba(row)[0, 1])
            observation_date = row.index[0]

            records.append(
                {
                    "ticker":     ticker,
                    "date":       observation_date.date().isoformat(),
                    "pred_date":  (observation_date + BDay(1)).date().isoformat(),
                    "prob_up":    round(prob_up, 4),
                    "direction":  "up" if prob_up >= 0.5 else "down",
                    "confidence": round(abs(prob_up - 0.5) * 2, 4),
                }
            )

        if not records:
            logger.warning("No predictions generated – check input data.")
            return pd.DataFrame()

        preds = pd.DataFrame(records)
        preds.sort_values("confidence", ascending=False, inplace=True)
        preds.reset_index(drop=True, inplace=True)
        logger.info("Generated %d predictions", len(preds))
        return preds

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _extract_latest_row(
        raw_df: pd.DataFrame, feature_cols: list[str]
    ) -> pd.DataFrame:
        """Return the last fully-populated feature row for one ticker."""
        with_features = fe.add_features(raw_df)

        # Find last row that has values for all required features
        available = with_features[feature_cols].dropna(how="any")
        if available.empty:
            raise ValueError("No complete feature rows available")

        return available.iloc[[-1]]  # keep DataFrame shape for predict_proba


# ── Script entry point ───────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys
    from stock_prediction_engine.data_loader import DataLoader
    from datetime import date
    from datetime import timedelta

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    loader    = DataLoader()
    predictor = Predictor()

    # Fetch just the last 150 days – enough to compute all rolling features
    end   = date.today().isoformat()
    start = (date.today() - timedelta(days=150)).isoformat()

    logger.info("Downloading latest data (%s → %s) …", start, end)
    ticker_dfs = loader.fetch(config.TICKERS, start, end)

    preds = predictor.predict_latest(ticker_dfs)
    print("\n--- Next-Day Predictions ---")
    print(preds.to_string(index=False))
    sys.exit(0)
