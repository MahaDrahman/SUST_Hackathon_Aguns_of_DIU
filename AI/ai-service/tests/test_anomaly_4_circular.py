"""Tests for detector 4 — circular activity."""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


def _tx(db, tx_id, ts, sender, receiver, amount=1000.0):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, sender_id, receiver_id) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            "cash_out",
            amount,
            f"H-{tx_id}",
            "success",
            sender,
            receiver,
        ),
    )


def test_circular_fires_on_ping_pong(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(4):
        _tx(
            seeded_db,
            f"a-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 60),
            "X",
            "Y",
        )
    for i in range(4):
        _tx(
            seeded_db,
            f"b-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 60),
            "Y",
            "X",
        )
    out = anomaly.detect_circular_activity(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "CIRCULAR_ACTIVITY"
    assert a["evidence"]["count_a_to_b"] == 4
    assert a["evidence"]["count_b_to_a"] == 4
    assert a["recommendation"] == "requires_review"


def test_circular_quiet_on_one_way(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(6):
        _tx(
            seeded_db,
            f"o-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 60),
            "X",
            "Y",
        )
    out = anomaly.detect_circular_activity(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_circular_quiet_on_self_loop(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(6):
        _tx(
            seeded_db,
            f"s-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 60),
            "X",
            "X",
        )
    out = anomaly.detect_circular_activity(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_circular_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(4):
        _tx(
            seeded_db,
            f"pa-{i}",
            now - timedelta(minutes=20) + timedelta(seconds=i * 60),
            "X",
            "Y",
        )
    for i in range(4):
        _tx(
            seeded_db,
            f"pb-{i}",
            now - timedelta(minutes=10) + timedelta(seconds=i * 60),
            "Y",
            "X",
        )
    out = anomaly.detect_circular_activity(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-T-4",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "CIRCULAR_ACTIVITY"
