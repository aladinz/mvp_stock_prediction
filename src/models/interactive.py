"""On-demand, ticker-specific directional forecasts."""

import re
from datetime import date, timedelta

import numpy as np
import pandas as pd

from src.features.engineer import FeatureEngineer
from src.ingestion.fetcher import DataFetcher
from src.models.trainer import ModelTrainer

HORIZONS = (1, 5, 10, 21)
_TICKER = re.compile(r"^[A-Z0-9^][A-Z0-9.^=-]{0,19}$")


def forecast_ticker(ticker: str, config: dict) -> dict:
    """Fetch history and train one model per horizon without changing the watchlist."""
    ticker = ticker.strip().upper()
    if not _TICKER.fullmatch(ticker):
        raise ValueError("Enter a valid Yahoo Finance ticker symbol.")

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
        accuracy = float((trainer.model.predict(test[columns]) == test["outcome"]).mean())
        trainer.train(labelled[columns], labelled["outcome"].astype(int))
        probability = float(trainer.model.predict_proba(features[columns].iloc[-1:])[0, 1])
        results.append({
            "trading_days": horizon,
            "prob_up": probability,
            "holdout_accuracy": accuracy,
            "holdout_samples": len(test),
        })

    return {
        "ticker": ticker,
        "as_of": pd.Timestamp(features.index[-1]).date().isoformat(),
        "forecasts": results,
    }
