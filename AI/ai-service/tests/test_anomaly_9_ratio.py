"""Tests for detector 9 — ratio drift."""

from datetime import datetime

from models.enums import ProviderEnum
from services import anomaly


def _daily_tx(db, day_str, cash_in, cash_out):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            f"T-{day_str}-in",
            "AG-014",
            "bkash",
            f"{day_str}T12:00:00",
            "cash_in",
            cash_in,
            "H-IN",
            "success",
        ),
    )
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            f"T-{day_str}-out",
            "AG-014",
            "bkash",
            f"{day_str}T15:00:00",
            "cash_out",
            cash_out,
            "H-OUT",
            "success",
        ),
    )


def test_ratio_drift_fires_on_sustained_shift(seeded_db):
    # 14 baseline days: ratio ~ 1.0 (balanced).
    # Use recent dates so they're inside SQLite's 'now - 30 days' window.
    from datetime import date, timedelta as td

    today = date.today()
    baseline_start = today - td(days=20)
    for d in range(14):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=10_000.0)
    # 2 recent days: cash_out jumps to 25k while cash_in stays 10k → ratio 2.5× baseline.
    for d in (14, 15):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=25_000.0)
    now = datetime(today.year, today.month, today.day, 0, 0, 0)
    out = anomaly.detect_ratio_drift(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "RATIO_DRIFT"
    assert a["evidence"]["ratio_shift"] > 2.0
    assert a["recommendation"] == "monitor"


def test_ratio_drift_quiet_on_stable_balance(seeded_db):
    from datetime import date, timedelta as td

    today = date.today()
    baseline_start = today - td(days=25)
    for d in range(20):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=10_000.0)
    now = datetime(today.year, today.month, today.day, 0, 0, 0)
    out = anomaly.detect_ratio_drift(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_ratio_drift_quiet_on_one_off_spike(seeded_db):
    """Only 1 day of drift — detector requires N consecutive."""
    from datetime import date, timedelta as td

    today = date.today()
    baseline_start = today - td(days=20)
    for d in range(14):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=10_000.0)
    _daily_tx(
        seeded_db,
        (baseline_start + td(days=14)).isoformat(),
        cash_in=10_000.0,
        cash_out=25_000.0,
    )
    _daily_tx(
        seeded_db,
        (baseline_start + td(days=15)).isoformat(),
        cash_in=10_000.0,
        cash_out=10_000.0,
    )
    now = datetime(today.year, today.month, today.day, 0, 0, 0)
    out = anomaly.detect_ratio_drift(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_ratio_drift_quiet_when_history_short(seeded_db):
    from datetime import date, timedelta as td

    today = date.today()
    baseline_start = today - td(days=10)
    for d in range(8):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=20_000.0)
    now = datetime(today.year, today.month, today.day, 0, 0, 0)
    out = anomaly.detect_ratio_drift(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    assert out == []


def test_ratio_drift_output_passes_pydantic_schema(seeded_db):
    from models.schemas import Anomaly
    from datetime import date, timedelta as td

    today = date.today()
    baseline_start = today - td(days=20)
    for d in range(14):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=10_000.0)
    for d in (14, 15):
        day = (baseline_start + td(days=d)).isoformat()
        _daily_tx(seeded_db, day, cash_in=10_000.0, cash_out=25_000.0)
    now = datetime(today.year, today.month, today.day, 0, 0, 0)
    out = anomaly.detect_ratio_drift(seeded_db, "AG-014", ProviderEnum.BKASH, now)
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-T-9",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "RATIO_DRIFT"
