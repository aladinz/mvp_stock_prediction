"""
Evaluation module.

Measures model performance on a held-out test period using standard
binary classification metrics plus directional accuracy.

Metrics reported
----------------
  accuracy    – fraction of correct direction calls
  precision   – precision on the "up" class
  recall      – recall on the "up" class
  f1          – harmonic mean of precision and recall
  auc_roc     – area under the ROC curve (threshold-free)
  n_samples   – number of test observations
"""

import json
import logging
from pathlib import Path

import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

logger = logging.getLogger(__name__)


class Evaluator:
    """Back-test the trained model against a held-out date range."""

    def __init__(self, model, feature_cols: list[str]) -> None:
        self.model = model
        self.feature_cols = feature_cols

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def evaluate(
        self,
        features: dict[str, pd.DataFrame],
        test_start: str,
        test_end: str,
    ) -> dict:
        """Compute and log classification metrics for the test window.

        Returns a dict of metrics (empty dict if test set is empty).
        """
        X_test, y_test = self._build_test_set(features, test_start, test_end)

        if X_test.empty:
            logger.warning("Empty test set for range %s → %s", test_start, test_end)
            return {}

        y_pred = self.model.predict(X_test)
        y_prob = self.model.predict_proba(X_test)[:, 1]

        metrics = {
            "accuracy": round(float(accuracy_score(y_test, y_pred)), 4),
            "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
            "recall": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
            "f1": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
            "auc_roc": round(float(roc_auc_score(y_test, y_prob)), 4),
            "n_samples": int(len(X_test)),
            "test_start": test_start,
            "test_end": test_end,
        }

        logger.info("Evaluation metrics: %s", metrics)
        print("\n--- Evaluation Report ---")
        print(classification_report(y_test, y_pred, target_names=["down", "up"]))
        return metrics

    def save_metrics(self, metrics: dict, path: str = "logs/metrics.json") -> None:
        """Persist the metrics dict to a JSON file."""
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as fh:
            json.dump(metrics, fh, indent=2)
        logger.info("Metrics saved → %s", out_path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _build_test_set(
        self,
        features: dict[str, pd.DataFrame],
        test_start: str,
        test_end: str,
    ) -> tuple[pd.DataFrame, pd.Series]:
        dfs: list[pd.DataFrame] = []
        for df in features.values():
            try:
                subset = df.loc[test_start:test_end, self.feature_cols + ["target"]].copy()
                dfs.append(subset)
            except KeyError:
                continue

        if not dfs:
            return pd.DataFrame(), pd.Series(dtype=int)

        combined = pd.concat(dfs).dropna()
        return combined[self.feature_cols], combined["target"]
