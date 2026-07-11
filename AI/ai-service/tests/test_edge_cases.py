"""Edge-case sweep — every documented limitation has a corresponding
test that proves the service behaves correctly under it."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from data_access import repository
from models.enums import ConfidenceEnum, ProviderEnum
from services import anomaly as anomaly_service
from services import forecaster


def test_empty_db_cold_start_returns_known_state(seeded_db):
    """Brand-new agent, zero transactions. ETA None or 0, confidence LOW
    or UNKNOWN, no crash."""
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=datetime(2026, 7, 11, 16, 0, 0),
    )
    # Confidence must be UNKNOWN or LOW on cold start, never HIGH
    assert result["confidence"] in (
        ConfidenceEnum.UNKNOWN.value,
        ConfidenceEnum.LOW.value,
    )
    # ETA may be None or 0 (no rate history); but never negative
    eta = result["eta_minutes"]
    if eta is not None:
        assert eta >= 0.0


def test_zero_balance_surfaces_warning(seeded_db):
    """Balance exactly 0 -> warning set, no negative ETA."""
    seeded_db.execute(
        "UPDATE balances SET current_balance = 0.0 WHERE provider_id = ?",
        ("bkash",),
    )
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=datetime(2026, 7, 11, 16, 0, 0),
    )
    assert result["current_balance"] == 0.0
    # A warning is expected when balance hits zero
    assert result["warning"] is not None


def test_negative_balance_clamped_not_propagated(seeded_db):
    """Upstream bug; balance comes through as -500. We clamp to 0; we
    never propagate a negative ETA."""
    seeded_db.execute(
        "UPDATE balances SET current_balance = -500.0 WHERE provider_id = ?",
        ("bkash",),
    )
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=datetime(2026, 7, 11, 16, 0, 0),
    )
    # Negative upstream data is clamped; never propagated
    assert result["current_balance"] == 0.0
    assert result["eta_minutes"] is None or result["eta_minutes"] >= 0.0


def test_very_large_transaction_does_not_overflow(seeded_db):
    """A 10M BDT transaction is unrealistic but must not crash and must
    produce a non-negative ETA. (burn_rate is a blend of EWMA + seasonal
    + naive, so we only assert the ETA invariants — the rate is checked
    separately in test_forecaster_calibration.)"""
    t0 = datetime(2026, 7, 11, 16, 0, 0)
    forecaster.update_ewma("AG-014", ProviderEnum.BKASH, 10_000_000.0, t0)
    result = forecaster.project_eta(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now=t0,
    )
    # burn_rate should at least reflect the high tx (or be capped / NaN-safe)
    assert result["burn_rate_bdt_per_min"] >= 0.0
    # ETA defined, non-negative
    eta = result["eta_minutes"]
    if eta is not None:
        assert eta >= 0.0


def test_all_5_detectors_handle_empty_db(seeded_db):
    """Run all detectors on an empty DB — none should raise."""
    now = datetime(2026, 7, 11, 16, 0, 0)
    for fn in (
        anomaly_service.detect_velocity,
        anomaly_service.detect_repeated_amounts,
        anomaly_service.detect_balance_conflict,
        anomaly_service.detect_circular_activity,
        anomaly_service.detect_failure_rate,
    ):
        out = fn(seeded_db, "AG-014", ProviderEnum.BKASH, now)
        assert isinstance(out, list)


def test_all_bangladesh_detectors_handle_empty_db(seeded_db):
    """The five new Bangladesh-specific detectors handle empty DB cleanly."""
    now = datetime(2026, 7, 11, 16, 0, 0)
    for fn in (
        anomaly_service.detect_counterparty_concentration,
        anomaly_service.detect_behavioral_distance,
        anomaly_service.detect_multi_account_linkage,
        anomaly_service.detect_graph_community,
        anomaly_service.detect_post_flag_churn,
    ):
        out = fn(seeded_db, "AG-014", ProviderEnum.BKASH, now)
        assert isinstance(out, list)
        assert out == []


def test_unknown_provider_string_to_enum():
    """ProviderEnum rejects unknown values — tested at the schema layer."""
    with pytest.raises(ValueError):
        ProviderEnum("mycustomprovider")


def test_ewma_handles_year_apart_transactions():
    """A 1-year gap in transactions should not break the EWMA update."""
    t0 = datetime(2025, 1, 1, 12, 0, 0)
    forecaster.update_ewma("AG-014", ProviderEnum.BKASH, 100.0, t0)
    forecaster.update_ewma(
        "AG-014",
        ProviderEnum.BKASH,
        200.0,
        t0 + timedelta(days=365),
    )
    # No crash, state is consistent
    state = forecaster._ewma_state.get("AG-014:bkash")
    assert state is not None


def test_combiner_handles_empty_input():
    """Empty list returns empty list — no crash."""
    assert anomaly_service.combine_anomalies([]) == []


def test_provider_enum_accepts_known_values():
    """All four MFS providers are accepted."""
    for name in ("bkash", "nagad", "rocket", "cash"):
        p = ProviderEnum(name)
        assert p.value == name


def test_repository_handles_missing_balance(db_conn):
    """An agent without any balance rows should return None, not crash."""
    val = repository.current_balance(db_conn, "AG-MISSING", ProviderEnum.BKASH)
    assert val is None


def test_repository_empty_transactions(db_conn):
    """An agent with no transactions should return an empty list."""
    rows = repository.recent_transactions(
        db_conn,
        "AG-MISSING",
        ProviderEnum.BKASH,
        since=datetime(2026, 7, 11, 0, 0, 0),
    )
    assert rows == []
