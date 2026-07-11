"""Tests for detectors 6a (odd-hour) and 6b (implausible travel)."""

from datetime import datetime, timedelta

from models.enums import ProviderEnum
from services import anomaly


# -----------------------------
# 6a — odd-hour
# -----------------------------


def _tx(db, tx_id, ts, hour_of_test_run=None):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            "cash_out",
            100.0,
            f"H-{tx_id}",
            "success",
        ),
    )


def test_odd_hour_quiet_on_no_recent_activity(seeded_db):
    now = datetime(2026, 7, 11, 16, 0, 0)
    out = anomaly.detect_odd_hour(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_odd_hour_falls_back_to_business_hours_when_no_history(seeded_db):
    """Without historical data (test DB is empty), use global
    business-hours fallback (8 AM – 10 PM)."""
    now = datetime(2026, 7, 11, 3, 0, 0)  # 3 AM
    # Insert two transactions at exactly hour 3 (inside the 60-minute window).
    _tx(seeded_db, "n-0", datetime(2026, 7, 11, 3, 5, 0))
    _tx(seeded_db, "n-1", datetime(2026, 7, 11, 3, 6, 0))
    out = anomaly.detect_odd_hour(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "ODD_HOUR_ACTIVITY"
    assert 3 in a["evidence"]["odd_hours"]
    assert a["recommendation"] == "monitor"


def test_odd_hour_respects_agent_history(seeded_db):
    """If the agent has transactions spanning ≥7 distinct hours in the
    last 14 days, the detector uses per-agent normal hours and only
    flags truly odd hours."""
    # Seed history at hours 3, 4, 5, 9, 10, 11, 12 (7 distinct hours).
    historical = datetime(2026, 7, 5, 0, 0, 0)
    seed_hours = [3, 4, 5, 9, 10, 11, 12]
    for offset, h in enumerate(seed_hours):
        ts = historical.replace(hour=h) + timedelta(days=offset % 4)
        _tx(seeded_db, f"hist-{h}", ts)
    now = datetime(2026, 7, 11, 3, 0, 0)
    # Stay at hour 3 so the agent's normal-hour history covers it.
    _tx(seeded_db, "fresh", datetime(2026, 7, 11, 3, 58, 0))
    out = anomaly.detect_odd_hour(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


# -----------------------------
# 6b — implausible travel
# -----------------------------


def _zone_tx(db, tx_id, ts, zone, account="H1"):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status, zone_id) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            "AG-014",
            "bkash",
            ts.isoformat(sep=" "),
            "cash_out",
            100.0,
            account,
            "success",
            zone,
        ),
    )


def test_implausible_travel_fires_on_speed_spike(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    # DHK-N → CTG-N is 264 km; 30 min = 528 km/h, well over 120.
    _zone_tx(seeded_db, "f-0", now - timedelta(minutes=30), "DHK-N")
    _zone_tx(seeded_db, "f-1", now, "CTG-N")
    out = anomaly.detect_implausible_travel(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "IMPLAUSIBLE_TRAVEL"
    assert a["evidence"]["from_zone"] == "DHK-N"
    assert a["evidence"]["to_zone"] == "CTG-N"
    assert a["evidence"]["speed_kmh"] > 120


def test_implausible_travel_quiet_on_reasonable_travel(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    # DHK-N → DHK-S is 15 km; 30 min = 30 km/h, normal.
    _zone_tx(seeded_db, "n-0", now - timedelta(minutes=30), "DHK-N")
    _zone_tx(seeded_db, "n-1", now, "DHK-S")
    out = anomaly.detect_implausible_travel(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_implausible_travel_skips_unknown_zones(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    _zone_tx(seeded_db, "u-0", now - timedelta(minutes=30), "MOON")
    _zone_tx(seeded_db, "u-1", now, "MARS")
    out = anomaly.detect_implausible_travel(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_implausible_travel_quiet_when_no_zones(seeded_db):
    now = datetime(2026, 7, 11, 16, 5, 0)
    _tx(seeded_db, "n-0", now - timedelta(minutes=10))
    _tx(seeded_db, "n-1", now)
    out = anomaly.detect_implausible_travel(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_implausible_travel_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    _zone_tx(seeded_db, "p-0", now - timedelta(minutes=30), "DHK-N")
    _zone_tx(seeded_db, "p-1", now, "CTG-N")
    out = anomaly.detect_implausible_travel(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-T-6b",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "IMPLAUSIBLE_TRAVEL"
