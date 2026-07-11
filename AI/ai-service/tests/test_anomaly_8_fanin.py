"""Tests for detector 8 — fan-in."""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


def _tx(db, tx_id, ts, sender, amount=2000.0):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, sender_id) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            "cash_in",
            amount,
            "H-RECEIVER",
            "success",
            sender,
        ),
    )


def test_fan_in_fires_on_many_distinct_senders(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(12):
        _tx(
            seeded_db,
            f"s-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 30),
            sender=f"SEND-{i:03d}",
            amount=5_000.0,
        )
    out = anomaly.detect_fan_in(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "FAN_IN_PATTERN"
    assert a["evidence"]["distinct_senders"] == 12
    assert a["recommendation"] == "requires_review"


def test_fan_in_quiet_on_few_senders(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(3):
        _tx(
            seeded_db,
            f"f-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 30),
            sender=f"SEND-{i:03d}",
        )
    out = anomaly.detect_fan_in(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_fan_in_quiet_when_volume_below_threshold(seeded_db):
    """Many senders but tiny total volume — does not fire."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(15):
        _tx(
            seeded_db,
            f"small-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 30),
            sender=f"S-{i:03d}",
            amount=10.0,
        )
    out = anomaly.detect_fan_in(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_fan_in_high_severity_when_lots_of_senders(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(25):
        _tx(
            seeded_db,
            f"big-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 20),
            sender=f"S-{i:03d}",
            amount=5000.0,
        )
    out = anomaly.detect_fan_in(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    assert out[0]["severity"] == "HIGH"


def test_fan_in_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(12):
        _tx(
            seeded_db,
            f"p-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 30),
            sender=f"S-{i:03d}",
            amount=5_000.0,
        )
    out = anomaly.detect_fan_in(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-T-8",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "FAN_IN_PATTERN"
