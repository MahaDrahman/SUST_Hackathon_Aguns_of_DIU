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
