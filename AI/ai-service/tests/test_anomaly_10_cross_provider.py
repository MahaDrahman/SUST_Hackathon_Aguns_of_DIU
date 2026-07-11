"""Tests for detector 10 — cross-provider timing."""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


def _tx(db, tx_id, ts, customer, provider, zone, account="H"):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, customer_id, zone_id) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            provider,
            ts.isoformat(sep=" "),
            "cash_out",
            2000.0,
            account,
            "success",
            customer,
            zone,
        ),
    )


def test_cross_provider_fires_on_co_occurrence(seeded_db):
    base = datetime(2026, 7, 11, 16, 0, 0)
    # Same customer, same zone, two different providers within 30 min.
    _tx(seeded_db, "T-a", base + timedelta(minutes=0), "C-001", "bkash", "DHK-N")
    _tx(seeded_db, "T-b", base + timedelta(minutes=5), "C-001", "nagad", "DHK-N")
    _tx(seeded_db, "T-c", base + timedelta(minutes=10), "C-001", "bkash", "DHK-N")
    _tx(seeded_db, "T-d", base + timedelta(minutes=15), "C-001", "nagad", "DHK-N")
    now = datetime(2026, 7, 11, 16, 30, 0)
    out = anomaly.detect_cross_provider_timing(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "CROSS_PROVIDER_TIMING"
    assert a["evidence"]["customer_id"] == "C-001"
    assert a["recommendation"] == "investigate"


def test_cross_provider_quiet_when_same_provider(seeded_db):
    base = datetime(2026, 7, 11, 16, 0, 0)
    _tx(seeded_db, "S-a", base, "C-002", "bkash", "DHK-N")
    _tx(seeded_db, "S-b", base + timedelta(minutes=5), "C-002", "bkash", "DHK-N")
    now = datetime(2026, 7, 11, 16, 30, 0)
    out = anomaly.detect_cross_provider_timing(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_cross_provider_quiet_when_zones_differ(seeded_db):
    base = datetime(2026, 7, 11, 16, 0, 0)
    _tx(seeded_db, "Z-a", base, "C-003", "bkash", "DHK-N")
    _tx(seeded_db, "Z-b", base + timedelta(minutes=5), "C-003", "nagad", "CTG-N")
    now = datetime(2026, 7, 11, 16, 30, 0)
    out = anomaly.detect_cross_provider_timing(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_cross_provider_quiet_when_only_one_cooccurrence(seeded_db):
    base = datetime(2026, 7, 11, 16, 0, 0)
    _tx(seeded_db, "O-a", base, "C-004", "bkash", "DHK-N")
    _tx(seeded_db, "O-b", base + timedelta(minutes=5), "C-004", "nagad", "DHK-N")
    now = datetime(2026, 7, 11, 16, 30, 0)
    out = anomaly.detect_cross_provider_timing(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_cross_provider_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    base = datetime(2026, 7, 11, 16, 0, 0)
    _tx(seeded_db, "P-a", base, "C-005", "bkash", "DHK-N")
    _tx(seeded_db, "P-b", base + timedelta(minutes=5), "C-005", "nagad", "DHK-N")
    _tx(seeded_db, "P-c", base + timedelta(minutes=10), "C-005", "bkash", "DHK-N")
    _tx(seeded_db, "P-d", base + timedelta(minutes=15), "C-005", "nagad", "DHK-N")
    now = datetime(2026, 7, 11, 16, 30, 0)
    out = anomaly.detect_cross_provider_timing(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-T-10",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "CROSS_PROVIDER_TIMING"
