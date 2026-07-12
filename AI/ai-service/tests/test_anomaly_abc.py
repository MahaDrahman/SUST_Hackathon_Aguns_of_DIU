"""Tests for detectors A, B, C."""

from datetime import datetime, timedelta

import pytest

from data_access import repository
from models.enums import ProviderEnum
from services import anomaly


@pytest.fixture
def seeded_with_txs(seeded_db):
    """Lay down a baseline of 60 normal transactions spaced over 7 days,
    same hour of day."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    rows = []
    for d in range(7):
        for m in range(60):
            rows.append(
                (
                    f"T-baseline-{d}-{m}",
                    "AG-014",
                    "bkash",
                    (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                    "cash_out",
                    200.0,
                    f"H-{d}-{m}",
                    "success",
                )
            )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    return seeded_db


def test_velocity_detector_fires_on_burst(seeded_with_txs):
    now = datetime(2026, 7, 11, 16, 5, 0)
    burst_t = now - timedelta(minutes=2)
    for i in range(12):
        repository.recent_transactions  # silence import
        seeded_with_txs.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-burst-{i}",
                "AG-014",
                "bkash",
                (burst_t + timedelta(seconds=i * 5)).isoformat(sep=" "),
                "cash_out",
                500.0,
                f"H-burst-{i}",
                "success",
            ),
        )
    out = anomaly.detect_velocity(seeded_with_txs, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) >= 1
    assert out[0]["type"] == "VELOCITY_SPIKE"
    assert "z_score" in out[0]["evidence"]
    assert out[0]["recommendation"] in ("verify", "monitor")


def test_velocity_detector_quiet_on_calm_period(seeded_with_txs):
    now = datetime(2026, 7, 11, 16, 5, 0)
    out = anomaly.detect_velocity(seeded_with_txs, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_repeated_amounts_detector_fires_on_cluster(seeded_with_txs):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(8):
        seeded_with_txs.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-rep-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=9) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "cash_out",
                5000.0 + (i % 2) * 50,
                f"H-rep-{i % 2}",
                "success",
            ),
        )
    out = anomaly.detect_repeated_amounts(
        seeded_with_txs, "AG-014", ProviderEnum.BKASH, now
    )
    assert len(out) >= 1
    a = out[0]
    assert a["type"] == "REPEATED_AMOUNT"
    assert a["evidence"]["amount_bucket_bdt"] == 5000
    assert a["evidence"]["count"] >= 5


def test_balance_conflict_fires_on_mismatch(seeded_db):
    seeded_db.execute(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        ("AG-014", "bkash", "2026-07-10T16:00:00", 8000.0),
    )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "T-in",
                "AG-014",
                "bkash",
                "2026-07-10T18:00:00",
                "cash_in",
                1000.0,
                "H-A",
                "success",
            ),
            (
                "T-out",
                "AG-014",
                "bkash",
                "2026-07-10T19:00:00",
                "cash_out",
                2000.0,
                "H-B",
                "success",
            ),
        ],
    )
    now = datetime(2026, 7, 11, 16, 0, 0)
    out = anomaly.detect_balance_conflict(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "BALANCE_CONFLICT"
    assert a["evidence"]["diff_pct"] > 0.05
    assert a["recommendation"] == "requires_review"


def test_balance_conflict_quiet_when_consistent(seeded_db):
    # Insert balances. The conftest fixture already seeded a balance row at
    # `2026-07-11T16:00:00`; we need a *newer* row to override the "reported"
    # value without colliding on the (agent, provider, ts) PRIMARY KEY.
    seeded_db.executemany(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash", "2026-07-10T16:00:00", 8000.0),
            ("AG-014", "bkash", "2026-07-11T16:01:00", 7000.0),
        ],
    )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                "T-in",
                "AG-014",
                "bkash",
                "2026-07-10T18:00:00",
                "cash_in",
                1000.0,
                "H-A",
                "success",
            ),
            (
                "T-out",
                "AG-014",
                "bkash",
                "2026-07-10T19:00:00",
                "cash_out",
                2000.0,
                "H-B",
                "success",
            ),
        ],
    )
    now = datetime(2026, 7, 11, 16, 0, 0)
    out = anomaly.detect_balance_conflict(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_adaptive_threshold_helper_floored_at_default():
    from services.adaptive_thresholds import adaptive_threshold

    assert adaptive_threshold([1.0, 2.0], default=3.0) == 3.0
    assert (
        adaptive_threshold(
            [1.0] * 100,
            default=3.0,
        )
        == 3.0
    )
    vals = [1.0] * 99 + [10.0]
    assert adaptive_threshold(vals, default=3.0) >= 3.0


def test_no_detector_uses_forbidden_words():
    import inspect
    from services import anomaly as a

    src = inspect.getsource(a)
    forbidden = ["fraud", "guilty", "attack", "block", "freeze"]
    for word in forbidden:
        assert word not in src.lower(), (
            f"Forbidden word '{word}' found in services/anomaly.py — "
            f"AI service is advisory-only and never uses fraud language."
        )


# -----------------------------
# Phase-6: VOLATILE regime auto-tuning
# -----------------------------


def test_velocity_widens_under_volatile_regime(seeded_with_txs):
    """A burst that fires under NORMAL regime should be quiet (or have
    a higher threshold) under VOLATILE — the threshold widens 1.5×."""
    from models.enums import RegimeEnum

    now = datetime(2026, 7, 11, 16, 5, 0)
    burst_t = now - timedelta(minutes=2)
    for i in range(8):
        seeded_with_txs.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-vburst-{i}",
                "AG-014",
                "bkash",
                (burst_t + timedelta(seconds=i * 5)).isoformat(sep=" "),
                "cash_out",
                500.0,
                f"H-vburst-{i}",
                "success",
            ),
        )
    # Under NORMAL: should fire.
    out_normal = anomaly.detect_velocity(
        seeded_with_txs, "AG-014", ProviderEnum.BKASH, now, regime=RegimeEnum.NORMAL
    )
    threshold_normal = (
        out_normal[0]["evidence"]["threshold_multiplier"] if out_normal else None
    )
    # Under VOLATILE: threshold widens.
    out_volatile = anomaly.detect_velocity(
        seeded_with_txs, "AG-014", ProviderEnum.BKASH, now, regime=RegimeEnum.VOLATILE
    )
    assert (
        any(a["evidence"].get("threshold_multiplier") == 1.5 for a in out_volatile)
        or not out_volatile
    ), "VOLATILE regime should stamp threshold_multiplier=1.5 when it fires"
    # And the effective threshold (when both fire) should be wider.
    if out_normal and out_volatile:
        assert out_volatile[0]["threshold_used"] >= out_normal[0]["threshold_used"]


def test_repeated_amount_widens_under_volatile_regime(seeded_with_txs):
    """A repeated-amount cluster that fires under NORMAL regime should
    require a wider cluster under VOLATILE (1.5× the count)."""
    from models.enums import RegimeEnum

    now = datetime(2026, 7, 11, 16, 5, 0)
    # 6 near-identical amounts at 5000 BDT — fires under NORMAL's MIN_COUNT=5
    # but NOT under VOLATILE's MIN_COUNT=7.5 (rounded up to 8).
    for i in range(6):
        seeded_with_txs.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-repvol-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=9) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "cash_out",
                5000.0,
                f"H-repvol-{i % 2}",
                "success",
            ),
        )
    out_normal = anomaly.detect_repeated_amounts(
        seeded_with_txs, "AG-014", ProviderEnum.BKASH, now, regime=RegimeEnum.NORMAL
    )
    out_volatile = anomaly.detect_repeated_amounts(
        seeded_with_txs, "AG-014", ProviderEnum.BKASH, now, regime=RegimeEnum.VOLATILE
    )
    # Under NORMAL the cluster fires.
    assert out_normal, "6-amount cluster should fire under NORMAL"
    # Under VOLATILE the cluster is below the widened threshold → quiet.
    assert out_volatile == [], (
        f"VOLATILE regime should suppress 6-tx cluster, got {out_volatile}"
    )


def test_latest_regime_for_agent_returns_normal_when_log_empty(seeded_db):
    """Safe default — when regime_log is empty for an (agent, provider)
    pair, return NORMAL so the detector threshold is unchanged."""
    val = repository.latest_regime_for_agent(seeded_db, "AG-014", ProviderEnum.BKASH)
    assert val == "NORMAL"


def test_record_regime_then_read_back(seeded_db):
    """Write a regime row, read it back via latest_regime_for_agent."""
    repository.record_regime(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        "VOLATILE",
        "2026-07-11 16:00:00",
    )
    assert (
        repository.latest_regime_for_agent(seeded_db, "AG-014", ProviderEnum.BKASH)
        == "VOLATILE"
    )


# -----------------------------
# Phase-7: adaptive threshold threading
# -----------------------------


def test_velocity_uses_active_threshold_when_set(seeded_db):
    """When active_thresholds has a multiplier for VELOCITY_SPIKE, the
    detector's threshold_used reflects it (1.0 × adaptive_mult)."""
    from datetime import datetime

    # Seed the multiplier table directly. Autouse fixture resets the
    # in-memory cache, so the next detector call will read this row.
    seeded_db.execute(
        "INSERT INTO active_thresholds(detector_name, multiplier, "
        "sample_size, computed_at) VALUES (?, ?, ?, ?)",
        ("VELOCITY_SPIKE", 1.2, 12, "2026-07-11 16:00:00"),
    )
    seeded_db.commit()

    # Build a velocity-burst scenario
    now = datetime(2026, 7, 11, 16, 5, 0)
    base = datetime(2026, 7, 4, 16, 0, 0)
    rows = []
    for d in range(7):
        for m in range(60):
            rows.append(
                (
                    f"T-v7-{d}-{m}",
                    "AG-014",
                    "bkash",
                    (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                    "cash_out",
                    200.0,
                    f"H-v7-{d}-{m}",
                    "success",
                )
            )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    burst_t = now - timedelta(minutes=2)
    for i in range(12):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
            "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-vb-{i}",
                "AG-014",
                "bkash",
                (burst_t + timedelta(seconds=i * 5)).isoformat(sep=" "),
                "cash_out",
                5000.0,
                f"H-vb-{i}",
                "success",
            ),
        )
    seeded_db.commit()

    out = anomaly.detect_velocity(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now,
    )
    # The detector should fire AND stamp adaptive_multiplier=1.2.
    assert out, "Expected velocity burst to fire"
    evidence = out[0]["evidence"]
    assert evidence["adaptive_multiplier"] == 1.2
    assert evidence["threshold_multiplier"] == 1.2
    # NORMAL regime → volatility_multiplier = 1.0
    assert evidence["volatility_multiplier"] == 1.0


def test_velocity_default_multiplier_when_no_override(seeded_db):
    """No active_thresholds row → adaptive_multiplier defaults to 1.0."""
    from datetime import datetime

    now = datetime(2026, 7, 11, 16, 5, 0)
    base = datetime(2026, 7, 4, 16, 0, 0)
    rows = []
    for d in range(7):
        for m in range(60):
            rows.append(
                (
                    f"T-vd-{d}-{m}",
                    "AG-014",
                    "bkash",
                    (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                    "cash_out",
                    200.0,
                    f"H-vd-{d}-{m}",
                    "success",
                )
            )
    seeded_db.executemany(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    burst_t = now - timedelta(minutes=2)
    for i in range(12):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
            "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-vb-d-{i}",
                "AG-014",
                "bkash",
                (burst_t + timedelta(seconds=i * 5)).isoformat(sep=" "),
                "cash_out",
                5000.0,
                f"H-vb-d-{i}",
                "success",
            ),
        )
    seeded_db.commit()

    out = anomaly.detect_velocity(
        seeded_db,
        "AG-014",
        ProviderEnum.BKASH,
        now,
    )
    assert out
    assert out[0]["evidence"]["adaptive_multiplier"] == 1.0
