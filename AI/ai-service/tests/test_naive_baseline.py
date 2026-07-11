"""Naive baseline tests — EWMA-based, no prophet dependency."""

import pandas as pd
import pytest

from services.naive_baseline import (
    ewma_cv_from_residuals,
    ewma_predict_daily,
    ewma_forecast_minutes_remaining,
    expand_daily_to_hourly,
)


def _daily_history(n=30, base=1000.0):
    """Create a simple daily history DataFrame."""
    return pd.DataFrame(
        {
            "ds": pd.date_range("2025-01-01", periods=n),
            "y": [base] * n,
        }
    )


# ── ewma_predict_daily ────────────────────────────────────────────


def test_ewma_predict_returns_correct_columns():
    out = ewma_predict_daily(_daily_history(), periods_days=6)
    assert list(out.columns) == ["ds", "yhat", "yhat_lower", "yhat_upper"]
    assert len(out) == 6


def test_ewma_predict_constant_history():
    out = ewma_predict_daily(_daily_history(n=14, base=500.0), periods_days=3)
    # Constant history → prediction ≈ the constant
    assert abs(out["yhat"].iloc[0] - 500.0) < 5.0


def test_ewma_predict_empty_returns_flat():
    out = ewma_predict_daily(pd.DataFrame(columns=["ds", "y"]), periods_days=2)
    assert len(out) == 2
    assert (out["yhat"] == 0.0).all()


# ── expand_daily_to_hourly ────────────────────────────────────────


def test_expand_sum_matches():
    daily = 24000.0
    hourly = expand_daily_to_hourly(daily)
    assert len(hourly) == 24
    assert abs(sum(hourly) - daily) < 0.01


def test_expand_all_nonnegative():
    hourly = expand_daily_to_hourly(10000.0)
    assert all(v >= 0.0 for v in hourly)


# ── ewma_forecast_minutes_remaining ───────────────────────────────


def test_minutes_remaining_normal():
    eta = ewma_forecast_minutes_remaining(
        current_balance_bdt=20_000.0,
        predicted_hourly_bdt=1200.0,
        safety_threshold_bdt=5_000.0,
    )
    # burn_per_min = 1200 / 60 = 20, (20000 - 5000) / 20 = 750
    assert eta == pytest.approx(750.0)


def test_minutes_remaining_zero_burn():
    assert (
        ewma_forecast_minutes_remaining(
            current_balance_bdt=20_000.0,
            predicted_hourly_bdt=0.0,
        )
        is None
    )


# ── ewma_cv_from_residuals ────────────────────────────────────────


def test_cv_constant_low():
    cv = ewma_cv_from_residuals(_daily_history(n=30, base=1000.0))
    assert cv == pytest.approx(0.0, abs=0.01)


def test_cv_short_history():
    hist = pd.DataFrame({"ds": ["2025-01-01"], "y": [500.0]})
    cv = ewma_cv_from_residuals(hist)
    assert cv == pytest.approx(0.5)
