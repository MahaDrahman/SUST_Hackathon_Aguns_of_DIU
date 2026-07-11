# Chunk 11 — Data Quality Service

**Phase:** 5 (Data quality + narration — adaptive feed-freshness)
**Depends on:** chunks 02 (schemas), 03 (data access), 04 (forecast
confidence downgrade), 05 (router layers real feed_status in)
**Blocks:** chunk 12 (narration includes data-quality templates)

---

## Goal

Implement `services/data_quality.py` per refined plan §5:

1. **Adaptive feed-freshness thresholds** per provider (a provider that
   posts every 2 minutes going quiet for 5 minutes is different from one
   that posts every 10 minutes).
2. **`recommended_confidence_cap`** — the highest confidence level any
   forecast may claim given the current freshness state. This is what the
   forecaster (chunk 05's `_layer_real_feed_status`) consults.
3. **Conflict log endpoint** — the historical balance-conflict log for
   the Data Quality View.

This chunk closes a feedback loop: chunks 04–05 used `feed_status="FRESH"`
as a placeholder; now there's a real `data_quality.all_provider_feed_
statuses()` that the forecast router can call.

## What to create

```
services/
├── __init__.py            (exists)
├── data_quality.py        ← this chunk
└── routers/
    └── data_quality.py    ← also this chunk
└── tests/
    └── test_data_quality.py
```

## File: `services/data_quality.py`

```python
"""Data quality service — refined plan §5.

Two responsibilities:
  1. Compute per-provider feed status with adaptive thresholds.
  2. Compute a recommended_confidence_cap that other modules consult.

The adaptive threshold is `max(3 * typical_interval, STALE_THRESHOLD_MIN
_FLOOR)`, where typical_interval is the median of inter-update deltas
in the trailing week. The `3 *` factor is the well-known "if a feed is
still 3× its usual cadence late, something is wrong" rule.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Dict, Optional

from data_access import repository
from models.enums import ConfidenceEnum, FeedStatusEnum, ProviderEnum


STALE_THRESHOLD_MIN_FLOOR = 5.0     # min stale threshold regardless of cadence
FEED_LOOKBACK_DAYS = 7
UNKNOWN_PROVIDER_CONFIDENCE_CAP = ConfidenceEnum.UNKNOWN
STALE_CONFIDENCE_CAP = ConfidenceEnum.LOW


def _adaptive_stale_threshold(provider_id: ProviderEnum, conn) -> float:
    """3 × the provider's median inter-update interval, floored at
    STALE_THRESHOLD_MIN_FLOOR."""
    intervals = repository.feed_intervals(conn, provider_id, FEED_LOOKBACK_DAYS)
    if not intervals:
        return STALE_THRESHOLD_MIN_FLOOR
    typical = median(intervals)
    return max(3.0 * typical, STALE_THRESHOLD_MIN_FLOOR)


def compute_provider_feed_status(
    provider_id: ProviderEnum, conn, now: Optional[datetime] = None,
) -> Dict:
    """Returns a dict matching ProviderFeedStatus (chunk 02)."""
    now = now or datetime.utcnow()
    last_ts = repository.feed_last_update(conn, provider_id)
    intervals = repository.feed_intervals(conn, provider_id, FEED_LOOKBACK_DAYS)
    typical = median(intervals) if intervals else None
    stale_threshold = _adaptive_stale_threshold(provider_id, conn)

    if last_ts is None:
        status = FeedStatusEnum.UNKNOWN
        age_minutes = None
    else:
        age_minutes = (now - last_ts).total_seconds() / 60.0
        status = (
            FeedStatusEnum.STALE if age_minutes > stale_threshold
            else FeedStatusEnum.FRESH
        )

    return {
        "provider_id": provider_id,
        "last_update_ts": last_ts,
        "age_minutes": age_minutes,
        "typical_interval_minutes": typical,
        "stale_threshold_minutes": stale_threshold,
        "status": status.value,
    }


def all_provider_feed_statuses(
    conn, now: Optional[datetime] = None,
) -> Dict[ProviderEnum, str]:
    """Compact mapping for downstream consumers (forecast router)."""
    return {
        pid: compute_provider_feed_status(pid, conn, now)["status"]
        for pid in ProviderEnum
    }


def compute_recommended_confidence_cap(
    feed_statuses: Dict[ProviderEnum, str],
) -> ConfidenceEnum:
    """The HIGHEST confidence any forecast may claim right now.

    UNKNOWN feed status dominates (cap to UNKNOWN).
    STALE feeds cap to LOW.
    All FRESH → HIGH.
    """
    statuses = set(feed_statuses.values())
    if FeedStatusEnum.UNKNOWN.value in statuses:
        return UNKNOWN_PROVIDER_CONFIDENCE_CAP
    if FeedStatusEnum.STALE.value in statuses:
        return STALE_CONFIDENCE_CAP
    return ConfidenceEnum.HIGH


# -----------------------------
# Balance conflict log (refined plan §5.3)
# -----------------------------
def list_recent_balance_conflicts(
    conn, limit: int = 50,
) -> list:
    """Read the alerts table for entries of type BALANCE_CONFLICT.

    This is the source for /data-quality/conflicts. The alerts table is
    written by Node.js — we just read it.
    """
    cur = conn.execute(
        """
        SELECT alert_id, agent_id, provider_id, severity, ts,
               expected_balance, reported_balance, diff_pct
        FROM alerts
        WHERE type = 'BALANCE_CONFLICT'
        ORDER BY ts DESC
        LIMIT ?
        """,
        (limit,),
    )
    return [dict(row) for row in cur.fetchall()]
```

## File: `routers/data_quality.py`

```python
"""Data quality router — refined plan §9.2 + §5.

GET /data-quality/feed-freshness      — current state of all providers
GET /data-quality/conflicts           — historical balance-conflict log
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, Query

from data_access import connection as db_connection
from models.enums import ConfidenceEnum, ProviderEnum
from models.schemas import (
    BalanceConflictEntry,
    DataQualityConflictsResponse,
    DataQualityFeedFreshnessResponse,
    ProviderFeedStatus,
)
from services import data_quality


router = APIRouter(prefix="/data-quality", tags=["data-quality"])


@router.get(
    "/feed-freshness",
    response_model=DataQualityFeedFreshnessResponse,
    summary="Adaptive-threshold feed freshness for every provider.",
)
def feed_freshness(conn=Depends(db_connection.get_connection)):
    providers: dict = {}
    raw_statuses = {}
    for pid in ProviderEnum:
        d = data_quality.compute_provider_feed_status(pid, conn)
        providers[pid] = ProviderFeedStatus.model_validate(d)
        raw_statuses[pid] = d["status"]
    cap = data_quality.compute_recommended_confidence_cap(raw_statuses)
    return DataQualityFeedFreshnessResponse(
        providers=providers,
        recommended_confidence_cap=cap,
    )


@router.get(
    "/conflicts",
    response_model=DataQualityConflictsResponse,
    summary="Recent balance-conflict log (read from Node.js's alerts table).",
)
def conflicts(
    limit: int = Query(50, ge=1, le=500),
    conn=Depends(db_connection.get_connection),
):
    rows = data_quality.list_recent_balance_conflicts(conn, limit)
    entries: List[BalanceConflictEntry] = []
    for r in rows:
        # The alert_id is a UUID; last_5_tx_ids isn't stored in the
        # alerts row in the standard schema — degrade gracefully.
        entries.append(BalanceConflictEntry(
            agent_id=r["agent_id"],
            provider_id=ProviderEnum(r["provider_id"]),
            expected_balance=r.get("expected_balance", 0.0),
            reported_balance=r.get("reported_balance", 0.0),
            diff_pct=r.get("diff_pct", 0.0),
            last_5_tx_ids=[],   # placeholder — Node.js can enrich
            detected_at=r["ts"],
        ))
    return DataQualityConflictsResponse(conflicts=entries)
```

## Mount in `app.py`

```python
from routers import data_quality as data_quality_router
app.include_router(data_quality_router.router)
```

## File: `tests/test_data_quality.py`

```python
"""Tests for the data quality service + router."""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import app
from models.enums import ConfidenceEnum, FeedStatusEnum, ProviderEnum
from services import data_quality


client = TestClient(app)


def _seed_feeds(conn, provider_id, timestamps):
    conn.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        [(provider_id, ts.isoformat(sep=" ")) for ts in timestamps],
    )


def test_adaptive_threshold_for_fast_posting_provider(seeded_db):
    """Provider posts every 2 minutes -> stale threshold = 6 minutes
    (3 * median)."""
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(seeded_db, "bkash",
                [base + timedelta(minutes=2 * i) for i in range(50)])
    status = data_quality.compute_provider_feed_status(
        ProviderEnum.BKASH, seeded_db,
        now=base + timedelta(minutes=99),
    )
    assert status["typical_interval_minutes"] == 2.0
    assert status["stale_threshold_minutes"] == 6.0


def test_adaptive_threshold_floor_at_5_minutes(seeded_db):
    """Provider with extremely tight posting (median 0.5 min) — still
    floor at STALE_THRESHOLD_MIN_FLOOR * 3 = 15 ... wait, actually no,
    the floor is STALE_THRESHOLD_MIN_FLOOR = 5 minutes. Verify."""
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(seeded_db, "bkash",
                [base + timedelta(seconds=30 * i) for i in range(50)])
    status = data_quality.compute_provider_feed_status(
        ProviderEnum.BKASH, seeded_db,
        now=base + timedelta(seconds=30 * 50 + 60),  # 1 minute past last
    )
    # typical = 0.5 min, 3*typical = 1.5 min, floored at 5.0
    assert status["stale_threshold_minutes"] == 5.0


def test_status_unknown_when_no_updates(seeded_db):
    status = data_quality.compute_provider_feed_status(
        ProviderEnum.BKASH, seeded_db,
    )
    assert status["status"] == FeedStatusEnum.UNKNOWN.value


def test_status_stale_when_over_threshold(seeded_db):
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(seeded_db, "bkash",
                [base + timedelta(minutes=2 * i) for i in range(50)])
    # 10 minutes past the last update — way over 6-min threshold
    status = data_quality.compute_provider_feed_status(
        ProviderEnum.BKASH, seeded_db,
        now=base + timedelta(minutes=99),
    )
    assert status["status"] == FeedStatusEnum.STALE.value


def test_status_fresh_within_threshold(seeded_db):
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(seeded_db, "bkash",
                [base + timedelta(minutes=2 * i) for i in range(50)])
    # 1 minute past last update — under threshold
    status = data_quality.compute_provider_feed_status(
        ProviderEnum.BKASH, seeded_db,
        now=base + timedelta(minutes=99 + 1),
    )
    assert status["status"] == FeedStatusEnum.FRESH.value


def test_confidence_cap_unknown_when_any_unknown(seeded_db):
    statuses = {
        ProviderEnum.BKASH: "FRESH",
        ProviderEnum.NAGAD: "UNKNOWN",
        ProviderEnum.ROCKET: "FRESH",
        ProviderEnum.CASH: "FRESH",
    }
    assert data_quality.compute_recommended_confidence_cap(statuses) == ConfidenceEnum.UNKNOWN


def test_confidence_cap_low_when_any_stale(seeded_db):
    statuses = {
        ProviderEnum.BKASH: "FRESH",
        ProviderEnum.NAGAD: "STALE",
        ProviderEnum.ROCKET: "FRESH",
        ProviderEnum.CASH: "FRESH",
    }
    assert data_quality.compute_recommended_confidence_cap(statuses) == ConfidenceEnum.LOW


def test_confidence_cap_high_when_all_fresh():
    statuses = {
        ProviderEnum.BKASH: "FRESH",
        ProviderEnum.NAGAD: "FRESH",
        ProviderEnum.ROCKET: "FRESH",
        ProviderEnum.CASH: "FRESH",
    }
    assert data_quality.compute_recommended_confidence_cap(statuses) == ConfidenceEnum.HIGH


def test_feed_freshness_endpoint_returns_4_providers(seeded_db):
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(seeded_db, "bkash",
                [base + timedelta(minutes=2 * i) for i in range(50)])
    r = client.get("/data-quality/feed-freshness")
    assert r.status_code == 200
    data = r.json()
    assert set(data["providers"].keys()) == {"bkash", "nagad", "rocket", "cash"}
    assert "recommended_confidence_cap" in data


def test_conflicts_endpoint_returns_empty_on_clean_alerts(seeded_db):
    r = client.get("/data-quality/conflicts")
    assert r.status_code == 200
    data = r.json()
    assert data["conflicts"] == []
```

## Verification

1. `pytest tests/test_data_quality.py -v` all green.
2. `pytest -v` (entire suite) green — no regressions in any earlier
   chunk's tests.
3. `uvicorn app:app --reload --port 8001` → `curl
   localhost:8001/data-quality/feed-freshness` returns a dict with all
   four providers and a `recommended_confidence_cap`.
4. With the staggered-feed test fixture, hit the endpoint and verify
   the stale provider appears with `status: STALE`.
5. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 12)

- [ ] All tests above pass.
- [ ] `/data-quality/feed-freshness` returns valid JSON.
- [ ] `/data-quality/conflicts` returns valid JSON (empty list on clean
      alerts).
- [ ] Adaptive threshold math is documented in the code (above the
      function) so a code reviewer can verify against the plan in 60
      seconds.
- [ ] `recommended_confidence_cap` is at most MEDIUM in any test where
      a stale feed exists — the forecast router from chunk 05 can now
      consume this.

## Coordination notes

- **The forecast router from chunk 05 is already prepared for this.**
  Its `_layer_real_feed_status` function imports `data_quality` lazily —
  by the time chunk 11 ships, that import succeeds and the real feed
  status takes effect. Verify with: ingest a stale feed, then
  `GET /forecast/AG-014` — confidence labels should drop accordingly.
- **`alerts` table is written by Node.js, not us.** `last_5_tx_ids` is
  not stored in the standard alerts schema; the conflicts endpoint
  returns an empty list for that field. If the Node.js side wants the
  full evidence, they should hit `/anomalies/{agent_id}` directly
  instead. Don't try to reverse-engineer this from a join.
- **The 5-minute `STALE_THRESHOLD_MIN_FLOOR`** is the safety floor for
  real-time use. A provider that genuinely posts every 30 seconds should
  not have its threshold drop to 1.5 minutes; 5 is the minimum reasonable
  detection window. The plan says so; preserve it.
- **The chunk 05 ↔ chunk 11 dependency is now resolved.** Confirm this
  in a smoke test: drive the stale-feed scenario, hit `/forecast` and
  `/data-quality/feed-freshness`, and verify both return consistent
  status values.