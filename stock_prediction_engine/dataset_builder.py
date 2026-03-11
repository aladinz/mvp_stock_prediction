"""
dataset_builder.py – Build a labelled, leakage-free ML dataset.

Steps
-----
1. Run feature engineering on each ticker's OHLCV DataFrame.
2. Attach the binary classification *target*:
       target = 1  if  close[t+1] > close[t]
       target = 0  otherwise
3. Drop the last row per ticker (no known label) and any NaN rows
   (feature warm-up period at the start).
4. Stack every ticker into one flat DataFrame ready for train/test splitting.

Public API
----------
DatasetBuilder.build(ticker_dfs)          → pd.DataFrame
DatasetBuilder.split(dataset, test_start) → (train_df, test_df)
"""

import logging

import pandas as pd

from stock_prediction_engine import feature_engineering as fe

logger = logging.getLogger(__name__)


class DatasetBuilder:
    """Convert per-ticker OHLCV dicts into a single, labelled feature matrix."""

    # ── Public ────────────────────────────────────────────────────────────────

    def build(self, ticker_dfs: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Stack all tickers into one labelled DataFrame.

        Parameters
        ----------
        ticker_dfs : dict[str, pd.DataFrame]
            Output of ``DataLoader.fetch()``.

        Returns
        -------
        pd.DataFrame
            Columns: all feature columns + ``target``.
            Index: DatetimeIndex (date of the *known* information, i.e. day T).
            A ``ticker`` column is preserved for reference.
        """
        frames: list[pd.DataFrame] = []
        for ticker, raw_df in ticker_dfs.items():
            try:
                labelled = self._process_ticker(ticker, raw_df)
                frames.append(labelled)
            except Exception as exc:
                logger.warning("Skipping %s – %s", ticker, exc)

        if not frames:
            raise ValueError(
                "No usable data after feature engineering. "
                "Check that tickers have sufficient history."
            )

        dataset = pd.concat(frames, axis=0)
        dataset.sort_index(inplace=True)
        logger.info(
            "Dataset built: %d rows × %d features across %d tickers",
            len(dataset),
            dataset.shape[1] - 2,  # exclude 'target' and 'ticker'
            len(frames),
        )
        return dataset

    @staticmethod
    def split(
        dataset: pd.DataFrame,
        test_start: str,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Time-aware train / test split.

        No shuffling – all rows before *test_start* are training data,
        all rows from *test_start* onwards are test data.
        """
        train = dataset.loc[:test_start].iloc[:-1]   # exclude test_start boundary
        test  = dataset.loc[test_start:]
        logger.info(
            "Split → train %d rows (%s – %s), test %d rows (%s – %s)",
            len(train), str(train.index.min())[:10], str(train.index.max())[:10],
            len(test),  str(test.index.min())[:10],  str(test.index.max())[:10],
        )
        return train, test

    @staticmethod
    def get_X_y(
        df: pd.DataFrame,
        feature_cols: list[str],
    ) -> tuple[pd.DataFrame, pd.Series]:
        """Extract predictor matrix X and label vector y from a dataset slice."""
        X = df[feature_cols]
        y = df["target"]
        return X, y

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _process_ticker(ticker: str, raw_df: pd.DataFrame) -> pd.DataFrame:
        """Feature-engineer one ticker and attach the leakage-free target."""
        df = fe.add_features(raw_df)

        # Target: 1 if tomorrow's close is higher than today's close, else 0
        # shift(-1) peeks at tomorrow's close; this is the label for *today*
        df["target"] = (df["close"].shift(-1) > df["close"]).astype(int)

        # Drop the last row – its target is NaN (we don't know tomorrow yet)
        df = df.iloc[:-1]

        # Drop the feature warm-up rows (NaN from rolling windows)
        df.dropna(inplace=True)

        df["ticker"] = ticker
        return df
