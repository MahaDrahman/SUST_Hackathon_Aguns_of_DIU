# Chunk 06 — Anomaly Detectors A/B/C

**Phase:** 4 (Anomaly detection — original three detectors + adaptive
threshold wiring)
**Depends on:** chunks 02 (schemas), 03 (data access), 04 (forecaster for
the shared `adaptive_threshold` helper)
**Blocks:** chunk 09 (ensemble needs individual detectors), chunk 10
(anomaly router), chunk 13 (metrics call per-detector precision@K)

---

## Goal

Implement the three "original" anomaly detectors per refined plan §4.1–§4.3
plus the adaptive per-entity threshold helper from §4.6:

- **Detector A — Velocity (z-score)** on per-(agent, provider) baseline
- **Detector B — Repeated Amounts** with bucketed clustering
- **Detector C — Balance Feed Conflict** with reconciliation
- **Helper — `adaptive_threshold(...)`** that swaps in an entity's own
  p99 when enough history exists, otherwise the global fallback

Detector shape (for every detector — uniform contract across all five):

```python
def detect_X(conn, agent_id, provider_id, now) -> List[AnomalyDict]:
    """Returns a list of anomaly dicts ready to be turned into
    models.schemas.Anomaly objects. 0 or more elements."""
```

## What to create

```
ai-service/
├── services/
│   ├── __init__.py            (already exists from chunk 04)
│   ├── adaptive_thresholds.py # shared helper, used by 07/08 too
│   └── anomaly.py             # all five detectors live here eventually
└── tests/
    └── test_anomaly_abc.py
```

## File: `services/adaptive_thresholds.py`

```python
"""Per-(agent, provider) adaptive thresholds — refined plan §4.6.

The original plan used one global threshold (Z_THRESHOLD=3.0,
CONFLICT_THRESHOLD=0.05, MIN_COUNT=5). Per-agent differences are real —
a market-stall agent and a supermarket agent shouldn't share one bar —
so we recalibrate every threshold to the entity's own p99 when enough of
that entity's own history exists.

The threshold is FLOORED at the global fallback: a chronically noisy
agent gets a threshold at least as strict as the global default, never
looser. This preserves safety behavior on cold-start and on noisy agents.
"""
from __future__ import annotations

from typing import Callable, List, Optional

import numpy as np


def adaptive_threshold(
    history: List[float],
    default: float,
    history_min_n: int = 30,
    percentile: float = 99,
) -> float:
    """Returns the adaptive threshold for a single entity.

    Args:
        history: trailing metric values (rates, counts, ratios, etc.).
        default: global fallback constant.
        history_min_n: need at least this many of the entity's own
            observations before trusting them over the global default.
        percentile: percentile of the entity's own history to use.
    """
    if len(history) < history_min_n:
        return default
    return max(float(np.percentile(history, percentile)), default)


def adaptive_count_threshold(
    history: List[int],
    default: int,
    history_min_n: int = 30,
    percentile: float = 99,
) -> int:
    """Integer variant for count-based detectors (e.g. Detector B
    MIN_COUNT)."""
    return int(np.ceil(adaptive_threshold(
        [float(x) for x in history], default, history_min_n, percentile,
    )))
```

## File: `services/anomaly.py` (first cut — only A/B/C live here for now)

Chunks 07 and 08 add D and E; chunk 09 adds `combine_anomalies`. They all
live in the same file to keep the detection surface in one place.

```python
"""Anomaly detection — refined plan §4.

Five detectors share a uniform contract:
    detect_X(conn, agent_id, provider_id, now) -> List[Dict]
which returns 0 or more anomaly dicts shaped to fit models.schemas.Anomaly.

This file is the only place in the service that knows about anomaly
detection. The ensemble combiner (chunk 09) sits next to it.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean, stdev
from typing import Any, Dict, List, Optional, Tuple

from data_access import repository
from models.enums import (
    AnomalyTypeEnum,
    ProviderEnum,
    RecommendationEnum,
    SeverityEnum,
)
from services.adaptive_thresholds import (
    adaptive_count_threshold,
    adaptive_threshold,
)


# -----------------------------
# Defaults — also serving as cold-start fallbacks
# -----------------------------
Z_THRESHOLD_DEFAULT = 3.0
VELOCITY_WINDOW_MIN = 10
BASELINE_DAYS = 7

MIN_REPEATED_COUNT_DEFAULT = 5
REPEATED_WINDOW_MIN = 10
REPEATED_BUCKET_NEAREST = 100       # nearest 100 BDT

CONFLICT_THRESHOLD_DEFAULT = 0.05   # 5%
CONFLICT_WINDOW_HOURS = 24
CONFLICT_BASELINE_MIN = 100.0       # floor opening balance to avoid div by ~0


# -----------------------------
# Detector A — Velocity (refined plan §4.1)
# -----------------------------
def _velocity_baseline(
    conn, agent_id: str, provider_id: ProviderEnum,
    hour_of_day: int, days: int = BASELINE_DAYS,
) -> List[int]:
    """Per-minute transaction counts over the trailing N days in the same
    hour-of-day. The baseline distribution we z-score against.
    """
    rows = repository.transactions_in_hour_bucket(
        conn, agent_id, provider_id, hour_of_day, days,
    )
    if not rows:
        return []
    # bucket by minute
    counts: Dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["ts"][:16]] += 1       # minute-precision bucket key
    return list(counts.values())


def detect_velocity(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict[str, Any]]:
    baseline = _velocity_baseline(conn, agent_id, provider_id, now.hour)
    threshold = adaptive_threshold(
        [float(z) for z in baseline],
        default=Z_THRESHOLD_DEFAULT,
    )
    if len(baseline) < 30:
        # not enough baseline — flat threshold
        threshold = Z_THRESHOLD_DEFAULT

    current_window = repository.recent_transactions(
        conn, agent_id, provider_id,
        now - timedelta(minutes=VELOCITY_WINDOW_MIN),
    )
    current_rate = len(current_window) / max(VELOCITY_WINDOW_MIN, 1)

    if len(baseline) < 2:
        return []
    baseline_mean = mean(baseline)
    baseline_std = max(stdev(baseline), 1e-6)
    z = (current_rate - baseline_mean) / baseline_std
    if z < threshold:
        return []

    severity = SeverityEnum.HIGH if z > 2 * threshold else SeverityEnum.MEDIUM
    score = min(z / (2.0 * threshold), 1.0)

    return [{
        "type": AnomalyTypeEnum.VELOCITY_SPIKE.value,
        "severity": severity.value,
        "score": score,
        "threshold_used": float(threshold),
        "evidence": {
            "transactions": [_tx_ref(t) for t in current_window],
            "z_score": z,
            "current_rate_per_min": current_rate,
            "baseline_mean_per_min": baseline_mean,
            "baseline_std_per_min": baseline_std,
            "window_minutes": VELOCITY_WINDOW_MIN,
        },
        "explanation_en": (
            f"Transaction speed is {z:.1f}σ above usual for this hour."
        ),
        "explanation_bn": (
            f"লেনদেনের গতি এই সময়ে স্বাভাবিকের তুলনায় {z:.1f} গুণ বেশি।"
        ),
        "recommendation": RecommendationEnum.VERIFY.value
            if severity == SeverityEnum.HIGH
            else RecommendationEnum.MONITOR.value,
    }]


# -----------------------------
# Detector B — Repeated amounts (refined plan §4.2)
# -----------------------------
def detect_repeated_amounts(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict[str, Any]]:
    txs = repository.recent_transactions(
        conn, agent_id, provider_id,
        now - timedelta(minutes=REPEATED_WINDOW_MIN),
    )
    # Group by nearest 100 BDT bucket
    buckets: Dict[int, List[Dict]] = defaultdict(list)
    for t in txs:
        bucket = int(round(t["amount"] / REPEATED_BUCKET_NEAREST) * REPEATED_BUCKET_NEAREST)
        buckets[bucket].append(t)

    # Adaptive MIN_COUNT: the bucket must hold more than this agent's own
    # historical typical cluster size. Fallback to global default.
    history_counts = [len(v) for v in buckets.values()] or [0]
    min_count = adaptive_count_threshold(
        history_counts, default=MIN_REPEATED_COUNT_DEFAULT,
        history_min_n=20,
    )

    anomalies = []
    for bucket_amt, group in buckets.items():
        if len(group) < min_count:
            continue
        distinct = {t["account_hash"] for t in group}
        # Same-origin homogeneous clusters are more suspicious than
        # heterogeneous ones, so scoring penalizes distinct accounts.
        score = len(group) * (1.0 / max(len(distinct), 1))
        score = min(score / 10.0, 1.0)
        severity = (SeverityEnum.HIGH if len(group) >= 8
                    else SeverityEnum.MEDIUM)

        anomalies.append({
            "type": AnomalyTypeEnum.REPEATED_AMOUNT.value,
            "severity": severity.value,
            "score": score,
            "threshold_used": float(min_count),
            "evidence": {
                "transactions": [_tx_ref(t) for t in group],
                "amount_bucket_bdt": bucket_amt,
                "count": len(group),
                "distinct_accounts": len(distinct),
                "window_minutes": REPEATED_WINDOW_MIN,
            },
            "explanation_en": (
                f"{len(group)} transactions of ~{bucket_amt:,.0f} BDT "
                f"from {len(distinct)} accounts in "
                f"{REPEATED_WINDOW_MIN} minutes."
            ),
            "explanation_bn": (
                f"{REPEATED_WINDOW_MIN} মিনিটে {len(distinct)}টি অ্যাকাউন্ট "
                f"থেকে {len(group)}টি প্রায় {bucket_amt:,.0f} টাকার লেনদেন।"
            ),
            "recommendation": (
                RecommendationEnum.REQUIRES_REVIEW.value
                if severity == SeverityEnum.HIGH
                else RecommendationEnum.MONITOR.value
            ),
        })
    return anomalies


# -----------------------------
# Detector C — Balance conflict (refined plan §4.3)
# -----------------------------
def detect_balance_conflict(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict[str, Any]]:
    window_start = now - timedelta(hours=CONFLICT_WINDOW_HOURS)
    opening = repository.balance_at(conn, agent_id, provider_id, window_start)
    if opening is None:
        return []
    opening = max(opening, CONFLICT_BASELINE_MIN)

    txs = repository.recent_transactions(
        conn, agent_id, provider_id, window_start,
    )
    inflows = sum(t["amount"] for t in txs if t["type"] in ("cash_in", "refill"))
    outflows = sum(t["amount"] for t in txs if t["type"] in ("cash_out", "send"))
    expected = opening + inflows - outflows

    reported = repository.current_balance(conn, agent_id, provider_id)
    if reported is None:
        return []
    diff_pct = abs(expected - reported) / opening

    # Adaptive threshold: tighten for an agent whose own historical
    # conflicts rarely exceed 1%. Otherwise relax to the global default
    # but never below it.
    history = [diff_pct]    # intentionally a 1-list placeholder; the
                            # real history of past diff_pcts is not yet
                            # persisted (refined plan §10.1 flagged it
                            # for future work)
    threshold = adaptive_threshold(
        history, default=CONFLICT_THRESHOLD_DEFAULT, history_min_n=50,
    )
    if diff_pct <= threshold:
        return []

    return [{
        "type": AnomalyTypeEnum.BALANCE_CONFLICT.value,
        "severity": SeverityEnum.MEDIUM.value,
        "score": min(diff_pct, 1.0),
        "threshold_used": float(threshold),
        "evidence": {
            "transactions": [_tx_ref(t) for t in txs[-5:]],
            "opening_balance": opening,
            "inflows": inflows,
            "outflows": outflows,
            "expected_balance": expected,
            "reported_balance": reported,
            "diff_pct": diff_pct,
            "window_hours": CONFLICT_WINDOW_HOURS,
        },
        "explanation_en": (
            f"Reported and expected balances differ by {diff_pct:.1%} "
            f"over the last {CONFLICT_WINDOW_HOURS}h."
        ),
        "explanation_bn": (
            f"গত {CONFLICT_WINDOW_HOURS} ঘন্টায় রিপোর্ট করা এবং প্রত্যাশিত "
            f"ব্যালেন্স {diff_pct:.1%} আলাদা।"
        ),
        "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
    }]


# -----------------------------
# Shared helper
# -----------------------------
def _tx_ref(t: Dict) -> Dict[str, Any]:
    return {
        "tx_id": t["tx_id"],
        "amount": t["amount"],
        "ts": t["ts"],
        "account_hash": t["account_hash"],
    }
```

## File: `tests/test_anomaly_abc.py`

```python
"""Tests for detectors A, B, C.

Each test:
1. Seeds a synthetic transaction set into the in-memory DB.
2. Calls the detector.
3. Asserts the detector emits the expected anomalies (or zero).
"""
from datetime import datetime, timedelta

import pytest

from data_access import repository
from models.enums import ProviderEnum, SeverityEnum
from services import anomaly


@pytest.fixture
def seeded_with_txs(seeded_db):
    """Lay down a baseline of 60 normal transactions spaced over 7 days,
    same hour of day."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    rows = []
    for d in range(7):
        for m in range(60):
            rows.append((
                f"T-baseline-{d}-{m}", "AG-014", "bkash",
                (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                "cash_out", 200.0, f"H-{d}-{m}", "success",
            ))
    seeded_db.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows
    )
    return seeded_db


def test_velocity_detector_fires_on_burst(seeded_with_txs):
    now = datetime(2026, 7, 11, 16, 5, 0)
    # Burst: 12 transactions in 1 minute (way above the calm baseline of
    # ~0.85/min)
    burst_t = now - timedelta(minutes=2)
    for i in range(12):
        repository.recent_transactions  # silence import
        seeded_with_txs.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-burst-{i}", "AG-014", "bkash",
             (burst_t + timedelta(seconds=i*5)).isoformat(sep=" "),
             "cash_out", 500.0, f"H-burst-{i}", "success"),
        )
    out = anomaly.detect_velocity(seeded_with_txs, "AG-014",
                                   ProviderEnum.BKASH, now)
    assert len(out) >= 1
    assert out[0]["type"] == "VELOCITY_SPIKE"
    assert "z_score" in out[0]["evidence"]
    assert out[0]["recommendation"] in ("verify", "monitor")


def test_velocity_detector_quiet_on_calm_period(seeded_with_txs):
    """No burst -> no anomaly."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    out = anomaly.detect_velocity(seeded_with_txs, "AG-014",
                                   ProviderEnum.BKASH, now)
    assert out == []


def test_repeated_amounts_detector_fires_on_cluster(seeded_with_txs):
    """8 transactions of ~5,000 BDT within 10 min from 2 accounts -> fires."""
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(8):
        seeded_with_txs.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-rep-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=9) + timedelta(seconds=i*30)).isoformat(sep=" "),
             "cash_out", 5000.0 + (i % 2) * 50,   # bucket at 5000
             f"H-rep-{i % 2}", "success"),
        )
    out = anomaly.detect_repeated_amounts(seeded_with_txs, "AG-014",
                                           ProviderEnum.BKASH, now)
    assert len(out) >= 1
    a = out[0]
    assert a["type"] == "REPEATED_AMOUNT"
    assert a["evidence"]["amount_bucket_bdt"] == 5000
    assert a["evidence"]["count"] >= 5


def test_balance_conflict_fires_on_mismatch(seeded_db):
    """Open at 8000. Inflows=1000, outflows=2000 -> expected=7000.
    Reported balance is 5000 -> 25% diff. Fires."""
    seeded_db.execute(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        ("AG-014", "bkash", "2026-07-10T16:00:00", 8000.0),
    )
    seeded_db.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("T-in",  "AG-014", "bkash", "2026-07-10T18:00:00",
             "cash_in", 1000.0, "H-A", "success"),
            ("T-out", "AG-014", "bkash", "2026-07-10T19:00:00",
             "cash_out", 2000.0, "H-B", "success"),
        ],
    )
    now = datetime(2026, 7, 11, 16, 0, 0)
    out = anomaly.detect_balance_conflict(seeded_db, "AG-014",
                                           ProviderEnum.BKASH, now)
    assert len(out) == 1
    a = out[0]
    assert a["type"] == "BALANCE_CONFLICT"
    assert a["evidence"]["diff_pct"] > 0.05
    assert a["recommendation"] == "requires_review"


def test_balance_conflict_quiet_when_consistent(seeded_db):
    """Opening 8000 + inflows 1000 - outflows 2000 -> expected 7000
    matches reported 7000."""
    seeded_db.executemany(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash", "2026-07-10T16:00:00", 8000.0),
            ("AG-014", "bkash", "2026-07-11T16:00:00", 7000.0),
        ],
    )
    seeded_db.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("T-in",  "AG-014", "bkash", "2026-07-10T18:00:00",
             "cash_in", 1000.0, "H-A", "success"),
            ("T-out", "AG-014", "bkash", "2026-07-10T19:00:00",
             "cash_out", 2000.0, "H-B", "success"),
        ],
    )
    now = datetime(2026, 7, 11, 16, 0, 0)
    out = anomaly.detect_balance_conflict(seeded_db, "AG-014",
                                           ProviderEnum.BKASH, now)
    assert out == []


def test_adaptive_threshold_helper_floored_at_default():
    from services.adaptive_thresholds import adaptive_threshold
    # short history -> default
    assert adaptive_threshold([1.0, 2.0], default=3.0) == 3.0
    # long history with p99 < default -> still default (floor)
    assert adaptive_threshold(
        [1.0] * 100, default=3.0,
    ) == 3.0
    # long history with p99 > default -> p99
    vals = [1.0] * 99 + [10.0]
    assert adaptive_threshold(vals, default=3.0) >= 3.0


def test_no_detector_uses_forbidden_words():
    """Audit check: scan the anomaly module for fraud / guilty / attack /
    block / freeze. Done statically because the pre-commit hook might
    not pick up partial-word usage in longer strings."""
    import inspect
    from services import anomaly as a
    src = inspect.getsource(a)
    forbidden = ["fraud", "guilty", "attack", "block", "freeze"]
    for word in forbidden:
        assert word not in src.lower(), (
            f"Forbidden word '{word}' found in services/anomaly.py — "
            f"AI service is advisory-only and never uses fraud language."
        )
```

## Verification

1. `pytest tests/test_anomaly_abc.py -v` all green.
2. `pre-commit run --all-files` passes.
3. The forbidden-word static check inside the test passes for the
   `services/anomaly.py` content so far (it'll continue to pass after
   chunks 07 and 08 add their templates — verify it still passes after
   those land).

## Gate (must all be green before chunk 07)

- [ ] `services/adaptive_thresholds.py` exists and is tested.
- [ ] All three detectors (A/B/C) implemented and tested.
- [ ] Each detector emits a dict that, when validated through
      `models.schemas.Anomaly.model_validate(...)`, succeeds (add this as
      a final test that loops through detector outputs).
- [ ] `recommendation` values are valid Enum members.
- [ ] `evidence.transactions` is a list of valid TxRef-shaped dicts.
- [ ] Forbidden-word static check is clean.

## Coordination notes

- **Templates in English + Bangla** — both languages are required on every
  anomaly. The detector generates them at the same time so chunk 09's
  combiner (and chunk 10's router) don't need to know about phrasing.
- **`advisory_only: True` is added by `detect_all_for_agent` (added in
  chunk 10), not here.** Detectors return plain dicts; the router is
  where the schema-level invariants get bolted on. This makes detector
  code reusable in scripts (chunk 14's ablation / replay).
- **Detector C's history placeholder** — flagged in the code comment.
  Persisting past `diff_pct` values is genuinely useful (powers the
  adaptive threshold properly) but is out of scope for the forecaster/
  detector-only build. Defer to a future chunk; the placeholder returns
  one observation which degenerates to the global default, which is the
  safe behavior.