"""Tests for Detector 12 — behavioral distance.

Covers identity-theft / sudden-deviation detection against entity baseline,
plus the cold-start population fallback.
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
    agent_id="AG-014",
    provider_id="bkash",
):
    db.execute(
        "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
        "amount, account_hash, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            tx_id,
            agent_id,
            provider_id,
            ts.isoformat(sep=" "),
            tx_type,
            amount,
            account_hash,
            "success",
        ),
    )


def test_behavioral_distance_fires_on_huge_deviation(seeded_db):
    """30 days of small daytime cash-outs, then a giant night cash-out → HIGH."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # 30 days of normal activity: small amount, midday.
    for i in range(30):
        day = now - timedelta(days=i + 2)
        for h in (10, 13, 16):
            _insert_tx(
                seeded_db,
                f"T-bd-{i}-{h}",
                day.replace(hour=h, minute=0, second=0),
                tx_type="cash_out",
                amount=500.0,
                account_hash="H-normal",
            )
    # Recent (last 24h) deviation: huge cash-out at 3 AM.
    _insert_tx(
        seeded_db,
        "T-bd-recent",
        now - timedelta(hours=3),
        tx_type="cash_out",
        amount=200000.0,  # ~400σ deviation at std≈500
        account_hash="H-normal",
    )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out, "Expected anomaly for huge deviation"
    a = out[0]
    assert a["type"] == "BEHAVIORAL_DISTANCE"
    assert a["severity"] == "HIGH"
    assert a["evidence"]["sigma_max"] >= 3.0
    assert a["evidence"]["cold_start"] is False


def test_behavioral_distance_quiet_on_steady_activity(seeded_db):
    """30 days of identical recent activity → no deviation."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(35):
        day = now - timedelta(days=i)
        for h in (10, 14):
            _insert_tx(
                seeded_db,
                f"T-steady-{i}-{h}",
                day.replace(hour=h, minute=0, second=0),
                tx_type="cash_out",
                amount=1000.0,
                account_hash="H-steady",
            )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_behavioral_distance_cold_start_fallback(seeded_db):
    """When sample_size < 30, uses population stats and stamps cold_start."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Only 5 baseline rows (cold start).
    for i in range(5):
        _insert_tx(
            seeded_db,
            f"T-cs-{i}",
            (now - timedelta(days=5) + timedelta(hours=i)).replace(hour=10),
            tx_type="cash_out",
            amount=1000.0,
        )
    # Recent: huge deviation.
    _insert_tx(
        seeded_db,
        "T-cs-recent",
        (now - timedelta(hours=2)),
        tx_type="cash_out",
        amount=500000.0,
    )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    a = out[0]
    assert a["evidence"]["cold_start"] is True
    assert a["evidence"]["baseline_sample_size"] < 30


def test_behavioral_distance_no_recent_activity_returns_empty(seeded_db):
    """No recent transactions → no anomaly."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Only old activity (> 24h ago).
    for i in range(30):
        _insert_tx(
            seeded_db,
            f"T-old-{i}",
            (now - timedelta(days=i + 2)),
            tx_type="cash_out",
            amount=1000.0,
        )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out == []


def test_behavioral_distance_passes_pydantic_schema(seeded_db):
    """Standard dict shape must validate as Anomaly."""
    from models.schemas import Anomaly

    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(30):
        day = now - timedelta(days=i + 2)
        for h in (10, 13, 16):
            _insert_tx(
                seeded_db,
                f"T-bds-{i}-{h}",
                day.replace(hour=h, minute=0, second=0),
                tx_type="cash_out",
                amount=500.0,
                account_hash="H-normal",
            )
    _insert_tx(
        seeded_db,
        "T-bds-recent",
        now - timedelta(hours=2),
        tx_type="cash_out",
        amount=200000.0,
        account_hash="H-normal",
    )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    a = Anomaly.model_validate(
        {
            **out[0],
            "anomaly_id": "ANM-TEST-012",
            "agent_id": "AG-014",
            "provider_id": ProviderEnum.BKASH,
            "advisory_only": True,
        }
    )
    assert a.advisory_only is True
    assert a.type.value == "BEHAVIORAL_DISTANCE"


def test_behavioral_distance_uses_cached_baseline_when_present(seeded_db):
    """Pre-seed the behavioral_features row → detector uses it and
    stamps cache_hit=True."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Any recent tx so the detector doesn't early-return.
    _insert_tx(
        seeded_db,
        "T-bdc-recent",
        now - timedelta(hours=2),
        tx_type="cash_out",
        amount=5000.0,
    )
    # Pre-seed the cache with a known baseline.
    seeded_db.execute(
        "INSERT INTO behavioral_features(agent_id, provider_id, as_of_date, "
        "mean_amount, std_amount, mean_hour, std_hour, weekday_mix, "
        "counterparty_concentration, sample_size, computed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "AG-014",
            "bkash",
            now.date().isoformat(),
            100.0,
            5.0,
            14.0,
            1.0,
            "{}",
            0.0,
            42,  # ≥ BEHAVIORAL_MIN_BASELINE_SAMPLES
            now.isoformat(sep=" "),
        ),
    )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    a = out[0]
    # The cached baseline had mean=100, std=5, so the recent tx of 5000
    # is enormous in z-scores — HIGH severity expected.
    assert a["evidence"]["cache_hit"] is True
    assert a["evidence"]["cold_start"] is False
    assert a["evidence"]["baseline_sample_size"] == 42  # honor cached value


def test_behavioral_distance_writes_baseline_after_compute(seeded_db):
    """A cold call with enough baseline data persists a new
    behavioral_features row so subsequent calls hit the cache.

    The detector uses a 30-day rolling baseline window AND excludes the
    trailing 24h "recent" window — so to land ≥ 30 rows in the baseline
    we seed 35 days of history × 2 rows/day (one at 02:00, one at 14:00)
    so the window slicing still leaves ≥ 30 baseline rows."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(35):
        day = now - timedelta(days=i + 2)
        for h in (2, 14):
            _insert_tx(
                seeded_db,
                f"T-bdw-{i}-{h}",
                day.replace(hour=h, minute=0, second=0),
                tx_type="cash_out",
                amount=750.0,
            )
    _insert_tx(
        seeded_db,
        "T-bdw-recent",
        now - timedelta(hours=2),
        tx_type="cash_out",
        amount=200000.0,
    )
    out = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out
    # The detector should have written a row.
    row = seeded_db.execute(
        "SELECT * FROM behavioral_features WHERE agent_id = ? AND "
        "provider_id = ? AND as_of_date = ?",
        ("AG-014", "bkash", now.date().isoformat()),
    ).fetchone()
    assert row is not None, "Baseline should be cached after a cold call"
    assert row["sample_size"] >= 30
    # And the second call should now hit that cache.
    out2 = anomaly.detect_behavioral_distance(
        seeded_db, "AG-014", ProviderEnum.BKASH, now
    )
    assert out2 and out2[0]["evidence"]["cache_hit"] is True