"""Tests for detector D — structuring / splitting."""

from datetime import datetime, timedelta


from models.enums import ProviderEnum
from services import anomaly


def test_structuring_fires_on_split_above_threshold(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-struct-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "cash_out",
                6000.0,
                "H-shared",
                "success",
            ),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "STRUCTURING_PATTERN"
    assert a["evidence"]["count"] == 5
    assert a["evidence"]["total_amount"] == 30000.0
    assert a["recommendation"] == "unusual"


def test_structuring_does_not_fire_on_single_large_tx(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    seeded_db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "T-big",
            "AG-014",
            "bkash",
            (now - timedelta(minutes=5)).isoformat(sep=" "),
            "cash_out",
            30000.0,
            "H-big",
            "success",
        ),
    )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_does_not_fire_below_threshold_total(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(4):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-small-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "cash_out",
                3000.0,
                "H-shop",
                "success",
            ),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_only_considers_cash_out_and_send(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-refill-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "refill",
                6000.0,
                "H-refill",
                "success",
            ),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_structuring_severity_escalates_at_high_total(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(10):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-high-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=14) + timedelta(seconds=i * 60)).isoformat(
                    sep=" "
                ),
                "cash_out",
                6000.0,
                "H-many",
                "success",
            ),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    assert out[0]["severity"] == "HIGH"


def test_structuring_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        seeded_db.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-s-{i}",
                "AG-014",
                "bkash",
                (now - timedelta(minutes=10) + timedelta(seconds=i * 30)).isoformat(
                    sep=" "
                ),
                "cash_out",
                6000.0,
                "H-shared",
                "success",
            ),
        )
    out = anomaly.detect_structuring(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-001",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.recommendation.value == "unusual"
