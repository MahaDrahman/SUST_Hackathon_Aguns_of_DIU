"""Naive baseline tests — no prophet dependency."""

import pandas as pd
import pytest

from services.naive_baseline import naive_predict, naive_forecast_minutes_remaining


def _history():
    return pd.DataFrame(
        {
            "ds": pd.date_range("2025-06-01", periods=48, freq="h"),
            "y": [100.0 + (i % 24) * 5.0 for i in range(48)],
        }
    )


def test_naive_predict_returns_correct_columns():
    out = naive_predict(_history(), periods_hours=6)
    assert list(out.columns) == ["ds", "yhat", "yhat_lower", "yhat_upper"]
    assert len(out) == 6


def test_naive_predict_uses_last_y():
    out = naive_predict(_history(), periods_hours=3)
    expected = 100.0 + 47 % 24 * 5.0
    assert (out["yhat"] == expected).all()


def test_naive_predict_empty_history_returns_flat():
    out = naive_predict(pd.DataFrame(columns=["ds", "y"]), periods_hours=2)
    assert len(out) == 2
    assert (out["yhat"] == 0.0).all()
    assert (out["yhat_lower"] == 0.0).all()
    assert (out["yhat_upper"] == 0.0).all()


def test_naive_forecast_minutes_remaining_normal():
    hist = pd.DataFrame(
        {
            "ds": pd.date_range("2025-06-01", periods=24, freq="h"),
            "y": [1200.0] * 24,
        }
    )
    eta = naive_forecast_minutes_remaining(
        current_balance_bdt=20_000.0,
        history=hist,
        safety_threshold_bdt=5_000.0,
    )
    assert eta == pytest.approx(750.0)


def test_naive_forecast_minutes_remaining_zero_burn_returns_none():
    hist = pd.DataFrame(
        {
            "ds": pd.date_range("2025-06-01", periods=24, freq="h"),
            "y": [0.0] * 24,
        }
    )
    assert (
        naive_forecast_minutes_remaining(
            current_balance_bdt=20_000.0,
            history=hist,
        )
        is None
    )
