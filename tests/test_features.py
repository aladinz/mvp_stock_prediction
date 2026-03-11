"""
Unit tests for FeatureEngineer.

All tests use synthetic OHLCV data so no network access is required.
"""

import numpy as np
import pandas as pd
import pytest

from src.features.engineer import FeatureEngineer


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def sample_ohlcv() -> pd.DataFrame:
    """100 trading days of synthetic OHLCV data."""
    rng = np.random.default_rng(42)
    n = 100
    dates = pd.date_range("2024-01-01", periods=n, freq="B")

    close = 100.0 * (1 + rng.standard_normal(n) * 0.01).cumprod()
    df = pd.DataFrame(
        {
            "open": close * (1 + rng.standard_normal(n) * 0.002),
            "high": close * (1 + np.abs(rng.standard_normal(n)) * 0.005),
            "low": close * (1 - np.abs(rng.standard_normal(n)) * 0.005),
            "close": close,
            "volume": rng.integers(1_000_000, 10_000_000, n).astype(float),
        },
        index=dates,
    )
    df.index.name = "date"
    return df


@pytest.fixture()
def engineer() -> FeatureEngineer:
    config = {
        "return_windows": [1, 5],
        "ma_windows": [10, 20],
        "rsi_period": 14,
        "volume_ma_window": 20,
    }
    return FeatureEngineer(config)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


def test_required_columns_present(engineer, sample_ohlcv):
    features = engineer.build_features(sample_ohlcv)
    expected = [
        "target",
        "return_1d",
        "return_5d",
        "price_ma10_ratio",
        "price_ma20_ratio",
        "rsi",
        "volatility_10d",
        "volatility_20d",
        "volume_change",
        "volume_ma_ratio",
        "high_low_range",
        "close_open_return",
        "day_of_week",
    ]
    for col in expected:
        assert col in features.columns, f"Missing column: {col}"


def test_target_is_binary(engineer, sample_ohlcv):
    features = engineer.build_features(sample_ohlcv)
    assert set(features["target"].unique()).issubset({0, 1})


def test_no_nan_after_build(engineer, sample_ohlcv):
    features = engineer.build_features(sample_ohlcv)
    assert features.isnull().sum().sum() == 0, "Feature matrix contains NaN values"


def test_rsi_within_valid_range(engineer, sample_ohlcv):
    features = engineer.build_features(sample_ohlcv)
    assert features["rsi"].between(0, 100).all(), "RSI outside [0, 100]"


def test_feature_column_list_matches_build(engineer, sample_ohlcv):
    """get_feature_columns() must exactly match the predictor columns in build_features()."""
    features = engineer.build_features(sample_ohlcv)
    declared = set(engineer.get_feature_columns())
    built = set(features.columns) - {"target"}
    assert declared == built, f"Mismatch: declared={declared - built}, missing={built - declared}"


def test_day_of_week_values(engineer, sample_ohlcv):
    features = engineer.build_features(sample_ohlcv)
    assert features["day_of_week"].between(0, 6).all()


def test_build_universe_features_skips_empty(engineer):
    good = pd.DataFrame(
        {
            "open": [100.0] * 60,
            "high": [101.0] * 60,
            "low": [99.0] * 60,
            "close": [100.0 + i * 0.1 for i in range(60)],
            "volume": [1_000_000.0] * 60,
        },
        index=pd.date_range("2024-01-01", periods=60, freq="B"),
    )
    good.index.name = "date"

    result = engineer.build_universe_features({"GOOD": good, "EMPTY": pd.DataFrame()})
    assert "GOOD" in result
    # EMPTY should either be absent or produce an empty DF, not raise
    assert result.get("EMPTY", pd.DataFrame()).empty
