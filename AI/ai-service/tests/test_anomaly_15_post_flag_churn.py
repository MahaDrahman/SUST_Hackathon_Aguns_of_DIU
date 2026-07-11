"""Tests for Detector 15 — post-flag churn.

Catches network contagion: when an agent is flagged, watch its first-
degree counterparties for sudden churn (mule retirement), exit cash-out,
or counterparty-set migration.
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
    agent_id="AG-014",
):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, sender_id, receiver_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            agent_id,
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


def _insert_alert(db, alert_id, agent_id, ts, severity="HIGH"):
    db.execute(
        "INSERT INTO alerts(alert_id, agent_id, provider_id, type, severity, ts) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (alert_id, agent_id, "bkash", "VELOCITY_SPIKE", severity, ts.isoformat(sep=" ")),
    )


def test_post_flag_churn_fires_on_churn_signal(seeded_db):
    """Watched counterparty's 7-day activity drops > 70% vs 30-day baseline."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Insert escalated alert for AG-014 in the last 7 days.
    _insert_alert(seeded_db, "ALR-1", "AG-014", now - timedelta(days=2))
    # Watched counterparty: heavy baseline activity (>5 in 30d), then quiet.
    # Use the watched account as account_hash so it's discoverable as
    # AG-014's counterparty AND its activity count is trackable.
    # All baseline txs must be OUTSIDE the recent 7-day window (i.e. day
    # 8+ ago) so the recent count is 0 and the drop is 100%.
    watched = "H-watched-churn"
    for i in range(15):  # 15 baseline txs in days 8..22.
        _insert_tx(
            seeded_db,
            f"T-pre-{i}",
            now - timedelta(days=i + 8),
            tx_type="cash_out",
            amount=300.0,
            account_hash=watched,
        )
    # Recent (last 7 days): zero activity for this watched account → churn.
    out = anomaly.detect_post_flag_churn(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out, "Expected churn anomaly"
    churn = next(a for a in out if a["evidence"]["subtype"] == "churn")
    assert churn["evidence"]["activity_drop_pct"] >= 0.7
    assert churn["severity"] == "HIGH"
    assert churn["recommendation"] == "investigate"
    assert churn["type"] == "POST_FLAG_CHURN"


def test_post_flag_churn_fires_on_exit_cashout(seeded_db):
    """A single cash_out > 3× the watched account's baseline max.

    To isolate the exit_cashout signal (and prevent churn from winning
    first) we keep some recent activity so the 7d vs 30d drop is below
    70%, while still having a single huge recent cash-out that exceeds
    3× the historical max.
    """
    now = datetime(2026, 7, 11, 16, 5, 0)
    _insert_alert(seeded_db, "ALR-2", "AG-014", now - timedelta(days=2))
    watched = "H-watched-exit"
    # Baseline: small repeated cash-outs, 8+ days old.
    for i in range(15):
        _insert_tx(
            seeded_db,
            f"T-pre2-{i}",
            now - timedelta(days=i + 8),
            tx_type="cash_out",
            amount=500.0,
            account_hash=watched,
        )
    # Some recent small activity (within last 7 days) — keeps churn
    # drop below 70%.
    for i in range(3):
        _insert_tx(
            seeded_db,
            f"T-recent-small-{i}",
            now - timedelta(days=i + 1, hours=2),
            tx_type="cash_out",
            amount=400.0,
            account_hash=watched,
        )
    # The exit: a huge recent cash-out at 10× baseline max.
    _insert_tx(
        seeded_db,
        "T-exit-huge",
        now - timedelta(days=1, hours=2),
        tx_type="cash_out",
        amount=5000.0,
        account_hash=watched,
    )
    out = anomaly.detect_post_flag_churn(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out, "Expected exit_cashout anomaly"
    subtypes = [a["evidence"]["subtype"] for a in out]
    assert "exit_cashout" in subtypes, f"Expected exit_cashout, got {subtypes}"
    a = next(x for x in out if x["evidence"]["subtype"] == "exit_cashout")
    assert a["severity"] == "HIGH"
    assert a["recommendation"] == "investigate"
    assert a["type"] == "POST_FLAG_CHURN"


def test_post_flag_churn_quiet_without_escalated_alert(seeded_db):
    """No escalated alert for this agent → no churn signal."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Lots of activity, but no alert has been escalated.
    for i in range(15):
        _insert_tx(
            seeded_db,
            f"T-q-{i}",
            now - timedelta(days=i + 5),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-quiet",
            receiver_id="CP-quiet",
        )
    out = anomaly.detect_post_flag_churn(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_post_flag_churn_quiet_when_baseline_too_thin(seeded_db):
    """Watched counterparty with < 5 baseline rows → skipped."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    _insert_alert(seeded_db, "ALR-3", "AG-014", now - timedelta(days=2))
    # Only 3 baseline rows — below the 5-row floor.
    for i in range(3):
        _insert_tx(
            seeded_db,
            f"T-thin-{i}",
            now - timedelta(days=i + 10),
            tx_type="cash_out",
            amount=500.0,
            account_hash="H-thin",
            receiver_id="H-thin-cp",
        )
    out = anomaly.detect_post_flag_churn(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_post_flag_churn_passes_pydantic_schema(seeded_db):
    """Standard dict shape must validate as Anomaly."""
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    _insert_alert(seeded_db, "ALR-4", "AG-014", now - timedelta(days=2))
    watched = "H-watched-schema"
    for i in range(15):
        _insert_tx(
            seeded_db,
            f"T-sch-{i}",
            now - timedelta(days=i + 8),
            tx_type="cash_out",
            amount=500.0,
            account_hash=watched,
        )
    _insert_tx(
        seeded_db,
        "T-sch-exit",
        now - timedelta(days=1, hours=2),
        tx_type="cash_out",
        amount=10000.0,
        account_hash=watched,
    )
    out = anomaly.detect_post_flag_churn(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-015",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "POST_FLAG_CHURN"