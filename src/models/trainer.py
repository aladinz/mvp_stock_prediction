"""
Model training module.

Supports two backends selectable via config:
  - LightGBM  (recommended – fast, handles feature interactions)
  - Logistic Regression via scikit-learn (no-dependency fallback / baseline)

Both expose `predict` / `predict_proba` so the rest of the pipeline is
backend-agnostic.
"""

import logging
import pickle
from pathlib import Path

import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

try:
    import lightgbm as lgb  # type: ignore

    _HAS_LGB = True
except ImportError:
    _HAS_LGB = False

logger = logging.getLogger(__name__)


class ModelTrainer:
    """Train and serialise a directional-return classifier."""

    def __init__(self, config: dict) -> None:
        self.model_type: str = config.get("type", "lightgbm")
        self.model_path = Path(config.get("model_path", "models/saved"))
        self.model_path.mkdir(parents=True, exist_ok=True)
        self.model = None  # populated after train() or load()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def build_training_dataset(
        self,
        features: dict[str, pd.DataFrame],
        feature_cols: list[str],
        train_start: str,
        train_end: str,
    ) -> tuple[pd.DataFrame, pd.Series]:
        """Stack per-ticker feature matrices into a single training set.

        Only rows whose index falls within [train_start, train_end] are
        included so the model never sees future data by accident.
        """
        dfs: list[pd.DataFrame] = []
        for ticker, df in features.items():
            try:
                subset = df.loc[train_start:train_end, feature_cols + ["target"]].copy()
                dfs.append(subset)
            except KeyError:
                logger.warning("Skipping %s – missing columns", ticker)

        if not dfs:
            raise ValueError(
                "No training data available. Check train_start / train_end in config."
            )

        combined = pd.concat(dfs).dropna()
        X = combined[feature_cols]
        y = combined["target"]
        return X, y

    def train(self, X: pd.DataFrame, y: pd.Series) -> None:
        """Fit the model on pre-built feature / label arrays."""
        if self.model_type == "lightgbm" and _HAS_LGB:
            self.model = lgb.LGBMClassifier(
                n_estimators=200,
                learning_rate=0.05,
                max_depth=4,
                min_child_samples=50,
                subsample=0.8,
                colsample_bytree=0.8,
                class_weight="balanced",
                random_state=42,
                verbose=-1,
            )
        else:
            if self.model_type == "lightgbm":
                logger.warning("lightgbm not installed – falling back to LogisticRegression")
            self.model = Pipeline(
                [
                    ("scaler", StandardScaler()),
                    (
                        "clf",
                        LogisticRegression(
                            C=0.1,
                            class_weight="balanced",
                            max_iter=1000,
                            random_state=42,
                        ),
                    ),
                ]
            )

        self.model.fit(X, y)
        logger.info(
            "Trained %s on %d samples × %d features",
            type(self.model).__name__,
            len(X),
            len(X.columns),
        )

    def save(self, name: str = "model.pkl") -> Path:
        """Serialise the fitted model with pickle and return its path."""
        if self.model is None:
            raise RuntimeError("No model to save – call train() first")
        path = self.model_path / name
        with open(path, "wb") as fh:
            pickle.dump(self.model, fh)
        logger.info("Model saved → %s", path)
        return path

    def load(self, name: str = "model.pkl") -> None:
        """Deserialise a previously saved model from disk."""
        path = self.model_path / name
        if not path.exists():
            raise FileNotFoundError(
                f"No saved model at {path}. Run 'python main.py train' first."
            )
        with open(path, "rb") as fh:
            self.model = pickle.load(fh)
        logger.info("Model loaded ← %s", path)
