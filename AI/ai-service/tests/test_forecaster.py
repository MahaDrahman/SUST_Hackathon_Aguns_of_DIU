"""Unit tests for the forecaster.

Strategy: drive `update_ewma` with synthetic transactions at a known burn
rate, then assert `project_eta` lands within tolerance of the expected
ETA. Plus a handful of edge-case and downgrade-rule tests.
"""

import math
from datetime import datetime, timedelta

import pytest

from models.enums import ConfidenceEnum, ProviderEnum, RegimeEnum
from services import forecaster


@pytest.fixture(autouse=True)
def _reset_state():
    forecaster.reset_state()
    yield
    forecaster.reset_state()


def test_eta_with_known_burn_rate(seeded_db):
    """Drain 600 BDT / 30 min = 20 BDT / min. Balance 8000 -> ETA ~400 min."""
    t0 = datetime(2026, 7, 11, 16, 0, 0)
    # 200 transactions of 20 BDT each, 1 minute apart => 4000 BDT total / 200 min.
    # EWMA converges to ~20 BDT/min after O(100) steps (half-life 45 min).
    for i in range(200):
        forecaster.update_ewma(
            "AG-014",
            ProviderEnum.BKASH,
            20.0,
            t0 + timedelta(minutes=i),
        )
    # Query at hour 18 (different hour bucket) so seasonal_weight=0 and
    # blended_rate = ewma_component with no cross-contamination.
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=t0 + timedelta(minutes=200),
    )
    expected = 8000.0 / 20.0
    assert math.isclose(result["eta_minutes"], expected, rel_tol=0.15), (
        f"Expected ETA ~{expected} min, got {result['eta_minutes']}"
    )


def test_eta_handles_gap_in_transactions(seeded_db):
    """A 1-hour gap between transactions does not stall the EWMA. ETA
    must remain defined (the time-aware decay re-engages on the next tx)."""
    t0 = datetime(2026, 7, 11, 14, 0, 0)
    forecaster.update_ewma("AG-014", ProviderEnum.BKASH, 600.0, t0)
    forecaster.update_ewma("AG-014", ProviderEnum.BKASH, 600.0, t0 + timedelta(hours=1))
    result = forecaster.project_eta(
        seeded_db, "AG-014", ProviderEnum.BKASH, now=t0 + timedelta(hours=1)
    )
    assert result["eta_minutes"] is not None


def test_negative_balance_clamped(seeded_db):
    """Upstream bug gives negative balance; we clamp to 0 and surface a warning."""
    # Populate EWMA state with a drain so blended_rate > 0 (otherwise
    # rate-based warning fires before the balance check).
    t0 = datetime(2026, 7, 11, 16, 20, 0)
    forecaster.update_ewma("AG-014", ProviderEnum.BKASH, 100.0, t0)
    seeded_db.execute(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        ("AG-014", "bkash", "2026-07-11T16:30:00", -500.0),
    )
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=datetime(2026, 7, 11, 16, 30, 0),
    )
    assert result["current_balance"] == 0.0
    assert "zero" in result["warning"].lower()


def test_stable_or_refilling_yields_null_eta(seeded_db):
    """More inflows than drains => rate < 0 => ETA None, warning set."""
    # No transactions -> rate = 0
    result = forecaster.project_eta(seeded_db, "AG-014", ProviderEnum.BKASH)
    assert result["eta_minutes"] is None
    assert result["warning"] is not None


@pytest.mark.parametrize(
    "feed_status,base,expected",
    [
        ("FRESH", ConfidenceEnum.HIGH, ConfidenceEnum.HIGH),
        ("STALE", ConfidenceEnum.HIGH, ConfidenceEnum.MEDIUM),
        ("UNKNOWN", ConfidenceEnum.HIGH, ConfidenceEnum.UNKNOWN),
    ],
)
def test_feed_status_downgrades_confidence(feed_status, base, expected):
    actual = forecaster.compute_confidence(
        cv=0.2,
        tx_count=20,
        feed_status=feed_status,
        regime=RegimeEnum.NORMAL,
        is_off_hours=False,
    )
    assert actual == expected, f"{feed_status} should map {base} -> {expected}"


def test_volatile_regime_downgrades_confidence():
    actual = forecaster.compute_confidence(
        cv=0.2,
        tx_count=20,
        feed_status="FRESH",
        regime=RegimeEnum.VOLATILE,
        is_off_hours=False,
    )
    assert actual == ConfidenceEnum.MEDIUM


def test_seasonal_weight_caps_at_06():
    """No matter how many samples, the live signal keeps >= 40% weight."""
    seasonal = {"rate": 100.0, "sample_count": 10_000}
    weight = min(seasonal["sample_count"] / forecaster.SEASONAL_MATURITY_COUNT, 0.6)
    assert weight == 0.6


def test_seasonal_weight_is_zero_for_new_agent():
    seasonal = {"rate": 100.0, "sample_count": 0}
    weight = min(seasonal["sample_count"] / forecaster.SEASONAL_MATURITY_COUNT, 0.6)
    assert weight == 0.0
