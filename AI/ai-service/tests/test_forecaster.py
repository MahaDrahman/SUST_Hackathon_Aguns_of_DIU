"""Tests for the pure EWMA forecaster."""

from __future__ import annotations

import pandas as pd
import pytest

from services.naive_baseline import (
    ewma_cv_from_residuals,
    ewma_predict_daily,
    expand_daily_to_hourly,
)
from services.forecaster import forecast


# ── EWMA predictor tests ──────────────────────────────────────────


class TestEwmaPredictDaily:
    def test_constant_series_returns_constant(self):
        """Flat history → prediction equals the constant."""
        history = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=30), "y": [1000.0] * 30}
        )
        pred = ewma_predict_daily(history, periods_days=1)
        assert len(pred) == 1
        assert abs(pred["yhat"].iloc[0] - 1000.0) < 1.0

    def test_increasing_series_predicts_upward(self):
        """Trending-up history → prediction is above the first value."""
        vals = list(range(100, 130))
        history = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=30), "y": vals}
        )
        pred = ewma_predict_daily(history, periods_days=1)
        assert pred["yhat"].iloc[0] > 100.0

    def test_empty_history_returns_zeros(self):
        history = pd.DataFrame(columns=["ds", "y"])
        pred = ewma_predict_daily(history, periods_days=3)
        assert len(pred) == 3
        assert (pred["yhat"] == 0.0).all()

    def test_prediction_bands_nonnegative(self):
        """Lower band should be clamped to ≥ 0."""
        history = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=10), "y": [10.0] * 10}
        )
        pred = ewma_predict_daily(history, periods_days=1)
        assert pred["yhat_lower"].iloc[0] >= 0.0

    def test_multi_day_prediction(self):
        history = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=14), "y": [500.0] * 14}
        )
        pred = ewma_predict_daily(history, periods_days=7)
        assert len(pred) == 7
        # All days should predict the same value for constant history
        assert abs(pred["yhat"].iloc[0] - pred["yhat"].iloc[6]) < 1.0


# ── Profile expansion tests ───────────────────────────────────────


class TestExpandDailyToHourly:
    def test_sum_equals_daily_total(self):
        """24 hourly values should sum to the daily total."""
        daily = 24000.0
        hourly = expand_daily_to_hourly(daily)
        assert len(hourly) == 24
        assert abs(sum(hourly) - daily) < 0.01

    def test_all_nonnegative(self):
        hourly = expand_daily_to_hourly(10000.0)
        assert all(v >= 0.0 for v in hourly)

    def test_evening_peak(self):
        """Hour 19 should be among the highest for cash_out."""
        hourly = expand_daily_to_hourly(24000.0, "cash_out")
        assert hourly[19] >= hourly[3]  # peak vs deep night

    def test_different_categories_different_profiles(self):
        """Different categories should produce different distributions."""
        co = expand_daily_to_hourly(24000.0, "cash_out")
        g2p = expand_daily_to_hourly(24000.0, "g2p")
        assert co != g2p


# ── CV / regime tests ─────────────────────────────────────────────


class TestEwmaCv:
    def test_constant_history_low_cv(self):
        history = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=30), "y": [1000.0] * 30}
        )
        cv = ewma_cv_from_residuals(history)
        assert cv == pytest.approx(0.0, abs=0.01)

    def test_volatile_history_higher_cv(self):
        """Volatile series should have higher CV than constant."""
        import random

        rng = random.Random(42)
        volatile = [1000 + rng.gauss(0, 300) for _ in range(30)]
        history_v = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=30), "y": volatile}
        )
        history_c = pd.DataFrame(
            {"ds": pd.date_range("2025-01-01", periods=30), "y": [1000.0] * 30}
        )
        assert ewma_cv_from_residuals(history_v) > ewma_cv_from_residuals(history_c)

    def test_short_history_returns_moderate(self):
        history = pd.DataFrame({"ds": ["2025-01-01"], "y": [500.0]})
        cv = ewma_cv_from_residuals(history)
        assert cv == pytest.approx(0.5)


# ── Integration: full forecast via DB ─────────────────────────────


class TestForecastIntegration:
    def test_forecast_with_seeded_data(self, seeded_daily_db):
        """Full forecast path through the DB."""
        conn = seeded_daily_db
        result = forecast(
            conn,
            agent_id="AG-014",
            provider_id="bkash",
            current_balance=50000.0,
        )
        assert result.agent_id == "AG-014"
        assert result.burn_rate_bdt_per_min >= 0.0
        assert result.confidence in ("HIGH", "MEDIUM", "LOW")
        assert result.regime in ("NORMAL", "VOLATILE")

    def test_empty_db_returns_warning(self, db_conn):
        """No data → warning about insufficient history."""
        result = forecast(
            db_conn,
            agent_id="AG-999",
            provider_id="bkash",
            current_balance=10000.0,
        )
        assert result.warning is not None
        assert "Insufficient" in result.warning
        assert result.burn_rate_bdt_per_min == 0.0

    def test_demand_multiplier_scales_forecast(self, seeded_daily_db):
        """Demand multiplier scales the output."""
        r1 = forecast(
            seeded_daily_db,
            agent_id="AG-014",
            provider_id="bkash",
            current_balance=50000.0,
            demand_mult=1.0,
        )
        r2 = forecast(
            seeded_daily_db,
            agent_id="AG-014",
            provider_id="bkash",
            current_balance=50000.0,
            demand_mult=2.0,
        )
        assert r2.burn_rate_bdt_per_min == pytest.approx(
            r1.burn_rate_bdt_per_min * 2.0, rel=1e-3
        )
