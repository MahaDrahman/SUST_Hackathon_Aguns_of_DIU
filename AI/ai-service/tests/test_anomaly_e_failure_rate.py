"""Tests for detector E — abnormal failure rate."""

from datetime import datetime, timedelta, timezone


from models.enums import ProviderEnum
from services import anomaly


def _insert_tx(db, tx_id, ts, status, amount=100.0):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            "cash_out",
            amount,
            f"H-{tx_id}",
            status,
        ),
    )


def test_failure_rate_fires_on_spike(seeded_db):
    base = datetime(2026, 7, 7, 16, 0, 0)
    for i in range(95):
        _insert_tx(seeded_db, f"b-ok-{i}", base + timedelta(minutes=i), "success")
    for i in range(5):
        _insert_tx(seeded_db, f"b-fail-{i}", base + timedelta(minutes=95 + i), "failed")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(12):
        _insert_tx(
            seeded_db,
            f"c-ok-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 30),
            "success",
        )
    for i in range(8):
        _insert_tx(
            seeded_db,
            f"c-fail-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=(12 + i) * 30),
            "failed",
        )
    out = anomaly.detect_failure_rate(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "ABNORMAL_FAILURE_RATE"
    assert a["severity"] == "HIGH"
    assert a["evidence"]["ratio"] > 4.0
    assert a["recommendation"] == "requires_review"
    assert len(a["evidence"]["failed_tx_ids"]) == 8


def test_failure_rate_quiet_on_normal_failure_ratio(seeded_db):
    base = datetime(2026, 7, 7, 16, 0, 0)
    for i in range(95):
        _insert_tx(seeded_db, f"n-ok-{i}", base + timedelta(minutes=i), "success")
    for i in range(5):
        _insert_tx(seeded_db, f"n-fail-{i}", base + timedelta(minutes=95 + i), "failed")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(19):
        _insert_tx(
            seeded_db,
            f"n-c-ok-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 20),
            "success",
        )
    _insert_tx(seeded_db, "n-c-fail-0", now - timedelta(minutes=1), "failed")
    out = anomaly.detect_failure_rate(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_failure_rate_quiet_on_insufficient_sample(seeded_db):
    base = datetime(2026, 7, 7, 16, 0, 0)
    for i in range(40):
        _insert_tx(seeded_db, f"q-b-{i}", base + timedelta(minutes=i), "success")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(3):
        _insert_tx(
            seeded_db,
            f"q-c-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 60),
            "failed",
        )
    out = anomaly.detect_failure_rate(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_failure_rate_handles_clean_baseline_floor(seeded_db):
    base = datetime(2026, 7, 7, 16, 0, 0)
    for i in range(50):
        _insert_tx(seeded_db, f"z-b-{i}", base + timedelta(minutes=i), "success")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(15):
        _insert_tx(
            seeded_db,
            f"z-c-ok-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 20),
            "success",
        )
    for i in range(5):
        _insert_tx(
            seeded_db,
            f"z-c-fail-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=(15 + i) * 20),
            "failed",
        )
    out = anomaly.detect_failure_rate(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    assert out[0]["severity"] == "HIGH"


def test_failure_rate_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    base = datetime(2026, 7, 7, 16, 0, 0)
    for i in range(95):
        _insert_tx(seeded_db, f"p-b-{i}", base + timedelta(minutes=i), "success")
    for i in range(5):
        _insert_tx(seeded_db, f"p-fail-{i}", base + timedelta(minutes=95 + i), "failed")
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(10):
        _insert_tx(
            seeded_db,
            f"p-c-ok-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 30),
            "success",
        )
    for i in range(10):
        _insert_tx(
            seeded_db,
            f"p-c-fail-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=(10 + i) * 30),
            "failed",
        )
    out = anomaly.detect_failure_rate(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    detected_at = now.replace(tzinfo=timezone.utc)
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-002",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
            "detected_at": detected_at,
        }
    )
    assert a.advisory_only is True
    assert a.recommendation.value == "requires_review"
