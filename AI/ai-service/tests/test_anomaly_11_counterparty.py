"""Tests for Detector 11 — counterparty concentration.

Covers gambling-proxy, pass-through wallet, and smurfing (Gini) signals.
"""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


def _insert_tx(
    db,
    tx_id,
    ts,
    tx_type="cash_out",
    amount=1000.0,
    account_hash="H-default",
    sender_id=None,
    receiver_id=None,
):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, sender_id, receiver_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            tx_type,
            amount,
            account_hash,
            "success",
            sender_id,
            receiver_id,
        ),
    )


def test_counterparty_concentration_gini_fires_on_skewed_outgoing(seeded_db):
    """Per-account Gini ≥ 0.70 (skewed: 1 large + many small) → outgoing_gini."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # 4 accounts, each gets 1 large + 4 tiny outgoing → Gini is high per account.
    for i, ah in enumerate(["H-A", "H-B", "H-C", "H-D"]):
        _insert_tx(
            seeded_db,
            f"T-g-big-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=50000.0,
            account_hash=ah,
        )
        for j in range(4):
            _insert_tx(
                seeded_db,
                f"T-g-small-{i}-{j}",
                now - timedelta(days=i + 1, minutes=j * 5),
                tx_type="cash_out",
                amount=10.0,
                account_hash=ah,
            )
    out = anomaly.detect_counterparty_concentration(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    subtypes = [a["evidence"]["subtype"] for a in out]
    assert "outgoing_gini" in subtypes, f"Expected outgoing_gini, got {subtypes}"
    gini_anom = next(a for a in out if a["evidence"]["subtype"] == "outgoing_gini")
    assert gini_anom["severity"] in ("MEDIUM", "HIGH")
    assert gini_anom["type"] == "COUNTERPARTY_CONCENTRATION"
    assert gini_anom["evidence"]["gini_outgoing"] >= 0.70


def test_counterparty_concentration_pass_through_fires(seeded_db):
    """≥ 3 counterparties with reciprocity ≥ 0.95 → pass_through signal."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Each cp is paid 1000 cash_in, then immediately cashes 1000 cash_out.
    for i, cp in enumerate(["CP-1", "CP-2", "CP-3", "CP-4"]):
        _insert_tx(
            seeded_db,
            f"T-ptin-{i}",
            now - timedelta(days=1, minutes=i * 4),
            tx_type="cash_in",
            amount=1000.0,
            account_hash=f"H-agent-{i}",
            sender_id=cp,
        )
        _insert_tx(
            seeded_db,
            f"T-ptout-{i}",
            now - timedelta(days=1, minutes=i * 4 + 1),
            tx_type="cash_out",
            amount=1000.0,
            account_hash=f"H-agent-{i}",
        )
    out = anomaly.detect_counterparty_concentration(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    subtypes = [a["evidence"]["subtype"] for a in out]
    assert "pass_through" in subtypes
    pt = next(a for a in out if a["evidence"]["subtype"] == "pass_through")
    assert pt["severity"] == "HIGH"
    assert pt["recommendation"] == "requires_review"


def test_counterparty_concentration_fast_respend_fires(seeded_db):
    """Median cash-in→cash-out gap < 60 min for ≥ 3 pairs → fast_respend."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # 4 cash_in→cash_out cycles, each within 30 min.
    for i in range(4):
        ah = f"H-bet-{i}"
        _insert_tx(
            seeded_db,
            f"T-betin-{i}",
            now - timedelta(days=i + 1, minutes=30),
            tx_type="cash_in",
            amount=2000.0,
            account_hash=ah,
            sender_id="BETTOR",
        )
        _insert_tx(
            seeded_db,
            f"T-betout-{i}",
            now - timedelta(days=i + 1, minutes=15),
            tx_type="cash_out",
            amount=2000.0,
            account_hash=ah,
        )
    out = anomaly.detect_counterparty_concentration(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    subtypes = [a["evidence"]["subtype"] for a in out]
    assert "fast_respend" in subtypes
    fr = next(a for a in out if a["evidence"]["subtype"] == "fast_respend")
    assert fr["evidence"]["median_respend_minutes"] < 60


def test_counterparty_concentration_quiet_on_normal_activity(seeded_db):
    """Normal mixed-direction transactions → no anomaly."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(5):
        _insert_tx(
            seeded_db,
            f"T-norm-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=500.0 + i * 50,  # varied amounts → Gini low
            account_hash=f"H-norm-{i}",
        )
    out = anomaly.detect_counterparty_concentration(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_counterparty_concentration_passes_pydantic_schema(seeded_db):
    """Standard dict shape must validate as Anomaly."""
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i, ah in enumerate(["H-A", "H-B", "H-C", "H-D"]):
        _insert_tx(
            seeded_db,
            f"T-p-big-{i}",
            now - timedelta(days=i + 1),
            tx_type="cash_out",
            amount=50000.0,
            account_hash=ah,
        )
        for j in range(4):
            _insert_tx(
                seeded_db,
                f"T-p-small-{i}-{j}",
                now - timedelta(days=i + 1, minutes=j * 5),
                tx_type="cash_out",
                amount=10.0,
                account_hash=ah,
            )
    out = anomaly.detect_counterparty_concentration(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out, "Expected at least one anomaly for skewed outgoing"
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-011",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "COUNTERPARTY_CONCENTRATION"