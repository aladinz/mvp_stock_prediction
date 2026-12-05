"""On-demand, ticker-specific directional forecasts."""

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score, roc_auc_score

from src.features.engineer import FeatureEngineer
from src.evaluation.interactive_backtest import backtest_holdout
from src.ingestion.fetcher import DataFetcher
from src.models.trainer import ModelTrainer
from shared.validation import normalize_yahoo_ticker

HORIZONS = (1, 5, 10, 21)


def holdout_metrics(actual, predicted, prob_up) -> dict:
    """Return metrics for the up class; undefined metrics are represented by None."""
    has_actual_up = bool(np.any(actual == 1))
    has_predicted_up = bool(np.any(predicted == 1))
    return {
        "holdout_accuracy": float(accuracy_score(actual, predicted)),
        "holdout_precision": float(precision_score(actual, predicted)) if has_predicted_up else None,
        "holdout_recall": float(recall_score(actual, predicted)) if has_actual_up else None,
        "holdout_f1": float(f1_score(actual, predicted)) if has_actual_up or has_predicted_up else None,
        "holdout_auc_roc": float(roc_auc_score(actual, prob_up)) if len(np.unique(actual)) == 2 else None,
    }


def forecast_ticker(ticker: str, config: dict) -> dict:
    """Fetch history and train one model per horizon without changing the watchlist."""
    ticker = normalize_yahoo_ticker(ticker)

    today = date.today()
    fetcher = DataFetcher(config["data"]["raw_path"])
    prices = fetcher.fetch_ticker(
        ticker, (today - timedelta(days=5 * 366)).isoformat(),
        (today + timedelta(days=1)).isoformat(),
    )
    if prices.empty:
        raise ValueError(f"No price history found for {ticker}; check the symbol or data connection.")
    return forecast_history(ticker, prices, config)


def forecast_history(ticker: str, prices: pd.DataFrame, config: dict) -> dict:
    """Fit models and evaluate on a later, purged chronological holdout."""
    prices = prices.sort_index()
    if prices.index.has_duplicates:
        raise ValueError("Price history contains duplicate dates.")
    engineer = FeatureEngineer(config["features"])
    columns = engineer.get_feature_columns()
    features = engineer.build_features(prices).replace([np.inf, -np.inf], np.nan)
    features = features.dropna(subset=columns)
    if features.empty or features.index[-1] != prices.index[-1]:
        raise ValueError(f"Latest price data for {ticker} has incomplete features.")

    results = []
    backtest = None
    for horizon in HORIZONS:
        future_close = prices["close"].shift(-horizon)
        target = (future_close > prices["close"]).where(future_close.notna())
        end_dates = pd.Series(prices.index, index=prices.index).shift(-horizon)
        labelled = features.join(target.rename("outcome")).join(end_dates.rename("outcome_date"))
        labelled = labelled.dropna(subset=["outcome", "outcome_date"])
        if len(labelled) < 200:
            raise ValueError(f"Not enough usable history for {ticker} at {horizon} trading days.")

        split = int(len(labelled) * 0.8)
        test = labelled.iloc[split:]
        train = labelled.iloc[:split]
        train = train[train["outcome_date"] < test.index[0]]
        if len(train) < 100 or train["outcome"].nunique() != 2 or labelled["outcome"].nunique() != 2:
            raise ValueError(f"Insufficient varied history for {ticker} at {horizon} trading days.")

        trainer = ModelTrainer(config["model"])
        trainer.train(train[columns], train["outcome"].astype(int))
        test_x = test[columns]
        predicted = trainer.model.predict(test_x)
        test_prob = trainer.model.predict_proba(test_x)[:, 1]
        metrics = holdout_metrics(test["outcome"].astype(int).to_numpy(), predicted, test_prob)
        if horizon == 1:
            try:
                backtest = backtest_holdout(prices, pd.Series(predicted, index=test.index))
            except ValueError as exc:
                backtest = {"error": str(exc)}
        estimator = getattr(trainer.model, "named_steps", {}).get("clf", trainer.model)
        model_name = type(estimator).__name__
        trainer.train(labelled[columns], labelled["outcome"].astype(int))
        probability = float(trainer.model.predict_proba(features[columns].iloc[-1:])[0, 1])
        results.append({
            "trading_days": horizon,
            "prob_up": probability,
            "model": model_name,
            "holdout_training_samples": len(train),
            **metrics,
            "holdout_samples": len(test),
            "holdout_start": pd.Timestamp(test.index[0]).date().isoformat(),
            "holdout_end": pd.Timestamp(test.index[-1]).date().isoformat(),
            "holdout_outcome_end": pd.Timestamp(test["outcome_date"].max()).date().isoformat(),
        })

    return {
        "ticker": ticker,
        "as_of": pd.Timestamp(features.index[-1]).date().isoformat(),
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "backtest": backtest,
        "forecasts": results,
    }
