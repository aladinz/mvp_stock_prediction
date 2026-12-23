import numpy as np
import pandas as pd
import pytest

from src.ingestion.fetcher import DataFetcher
from src.opportunities.direction_statistics import direction_statistics


def prices(closes):
    return pd.DataFrame({"close": closes}, index=pd.bdate_range("2020-01-01", periods=len(closes)))


def test_statistics_count_flat_days_and_signed_daily_moves(monkeypatch, tmp_path):
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: prices([100, 110, 110, 99, 108.9]))
    result = direction_statistics(" test ", 20, str(tmp_path))
    assert result["ticker"] == "TEST"
    assert result["sessions"] == 4
    assert result["up_rate"] == 50
    assert result["down_rate"] == 25
    assert result["flat_count"] == 1
    assert result["average_up_move"] == pytest.approx(10)
    assert result["average_down_move"] == pytest.approx(-10)


@pytest.mark.parametrize("period", [20, 60, 90, 120])
def test_period_uses_exact_number_of_returns_and_previous_close(monkeypatch, tmp_path, period):
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: prices(range(100, 230)))
    result = direction_statistics("TEST", period, str(tmp_path))
    assert result["sessions"] == period
    assert result["up_rate"] == 100
    assert result["down_rate"] == 0
    assert result["average_down_move"] is None
    assert result["average_up_move"] == pytest.approx(
        sum(100 / previous for previous in range(229 - period, 229)) / period
    )


def test_flat_only_and_current_bar_exclusion(monkeypatch, tmp_path):
    today = pd.Timestamp.now(tz="UTC").normalize().tz_localize(None)
    frame = pd.DataFrame({"close": [100, 100, 200]}, index=[today - pd.Timedelta(days=2), today - pd.Timedelta(days=1), today])
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: frame)
    result = direction_statistics("TEST", 20, str(tmp_path))
    assert result["sessions"] == 1
    assert result["flat_count"] == 1
    assert result["up_rate"] == result["down_rate"] == 0
    assert result["average_up_move"] is result["average_down_move"] is None


@pytest.mark.parametrize("closes", [[100], [100, np.nan], [100, 0], [100, np.inf]])
def test_unusable_prices_are_reported(monkeypatch, tmp_path, closes):
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: prices(closes))
    with pytest.raises(ValueError):
        direction_statistics("TEST", 20, str(tmp_path))


def test_invalid_period_and_ticker_are_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(DataFetcher, "fetch_ticker", lambda *args: pytest.fail("unexpected fetch"))
    with pytest.raises(ValueError, match="Period"):
        direction_statistics("TEST", 21, str(tmp_path))
    with pytest.raises(ValueError, match="ticker"):
        direction_statistics("../TEST", 20, str(tmp_path))
