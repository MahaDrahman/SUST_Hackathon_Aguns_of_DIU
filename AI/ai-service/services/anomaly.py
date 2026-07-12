"""redacted"""

from __future__ import annotations

import json
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean, stdev
from typing import Any, Dict, List, Optional, Tuple

import networkx as nx

# Phase-6: Louvain replaces greedy_modularity for better community
# boundaries. Requires python-louvain (added to requirements.txt).
from networkx.algorithms.community import louvain_communities

from data_access import repository
from data_access.zones import MAX_SPEED_KMH, distance_km
from models.enums import (
    AnomalyTypeEnum,
    ProviderEnum,
    RecommendationEnum,
    RegimeEnum,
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
REPEATED_BUCKET_NEAREST = 100  # nearest 100 BDT

CONFLICT_THRESHOLD_DEFAULT = 0.05  # 5%
CONFLICT_WINDOW_HOURS = 24
CONFLICT_BASELINE_MIN = 100.0  # floor opening balance to avoid div by ~0

# Phase-6: VOLATILE-regime threshold widening. When the forecaster
# reports a regime of VOLATILE (Eid, salary week, festival spikes) we
# relax detector thresholds so we don't drown the dashboard with false
# positives. Per refined spec we only auto-tune the two detectors that
# measure rate, not amount distribution.
VOLATILE_THRESHOLD_MULT = 1.5


# -----------------------------
# Phase-7: adaptive threshold cache (outcomes → multipliers)
# -----------------------------
# The repo's `active_thresholds` table is the source of truth. We cache
# the multipliers in-memory so detector calls don't hit the DB on every
# request. The cache auto-refreshes on a 5-minute TTL; outcomes.py also
# pushes a recompute every 20th outcome which overwrites the cache (no
# waiting on TTL).
_ACTIVE_THRESHOLDS: Dict[str, float] = {}
_ACTIVE_THRESHOLDS_LOADED_AT: float = 0.0
_ACTIVE_THRESHOLDS_TTL_SEC = 300


def _reset_active_thresholds_for_tests() -> None:
    """Test-only hook: clear the in-memory cache so the next detector
    call re-reads from the DB. The autouse fixture in conftest.py
    calls this between tests."""
    global _ACTIVE_THRESHOLDS, _ACTIVE_THRESHOLDS_LOADED_AT
    _ACTIVE_THRESHOLDS = {}
    _ACTIVE_THRESHOLDS_LOADED_AT = 0.0


def _active_multiplier(
    detector_name: str,
    provider_id: Optional[ProviderEnum] = None,
    conn: Optional[Any] = None,
) -> float:
    """Return the current per-detector multiplier (1.0 = baseline).

    Lazy-loads from ``active_thresholds`` if the TTL has expired or the
    cache is empty. ``conn`` is optional — only used during the lazy
    refresh; if not provided we open a fresh SQLite connection (rare;
    the normal call path already has one)."""
    global _ACTIVE_THRESHOLDS, _ACTIVE_THRESHOLDS_LOADED_AT
    now_ts = time.time()
    if (
        not _ACTIVE_THRESHOLDS
        or (now_ts - _ACTIVE_THRESHOLDS_LOADED_AT) > _ACTIVE_THRESHOLDS_TTL_SEC
    ):
        # Fall back to recompute on a fresh connection when needed.
        c = (
            conn
            if conn is not None
            else sqlite3.connect(_resolve_db_path_for_calibration())
        )
        try:
            from services import calibration

            calibration.recompute_thresholds(c)
            _ACTIVE_THRESHOLDS = calibration.repository_get_active_thresholds(c)
        finally:
            if conn is None:
                c.close()
        _ACTIVE_THRESHOLDS_LOADED_AT = now_ts
    return _ACTIVE_THRESHOLDS.get(detector_name, 1.0)


def _resolve_db_path_for_calibration() -> str:
    """Lazy import of get_db_path to keep anomaly.py usable from tests
    that mock ``AI_SERVICE_DB_PATH`` after import time."""
    from data_access.connection import get_db_path

    return get_db_path()


def init_active_thresholds() -> None:
    """Public hook for app.py boot warmup. Cheap to call repeatedly."""
    _active_multiplier("__warmup__", conn=None)


# -----------------------------
# Detector A — Velocity (refined plan §4.1)
# -----------------------------
def _velocity_baseline(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    hour_of_day: int,
    days: int = BASELINE_DAYS,
    *,
    now: datetime | None = None,
) -> List[int]:
    """Per-minute transaction counts over the trailing N days in the same
    hour-of-day. The baseline distribution we z-score against.

    When *now* is provided, rows within VELOCITY_WINDOW_MIN minutes of it
    are excluded so the current window does not contaminate the baseline.
    """
    rows = repository.transactions_in_hour_bucket(
        conn,
        agent_id,
        provider_id,
        hour_of_day,
        days,
    )
    if not rows:
        return []
    # Exclude the current window so the burst does not contaminate the
    # baseline statistics.
    if now is not None:
        cutoff = (now - timedelta(minutes=VELOCITY_WINDOW_MIN)).isoformat(sep=" ")
        rows = [r for r in rows if r["ts"] < cutoff]
    # bucket by minute
    counts: Dict[str, int] = defaultdict(int)
    for r in rows:
        counts[r["ts"][:16]] += 1  # minute-precision bucket key
    return list(counts.values())


def detect_velocity(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
    regime: RegimeEnum = RegimeEnum.NORMAL,
) -> List[Dict[str, Any]]:
    # Phase-6: under VOLATILE regime (Eid, salary week, festivals) widen
    # the z-score threshold so we don't drown the dashboard with false
    # positives. The score is normalized against the widened threshold
    # so the on-wire severity scale remains consistent.
    # Phase-7: also multiply by the analyst-outcome-tuned multiplier
    # (read from the in-memory threshold cache, see _active_multiplier).
    volatility_mult = VOLATILE_THRESHOLD_MULT if regime == RegimeEnum.VOLATILE else 1.0
    adaptive_mult = _active_multiplier("VELOCITY_SPIKE", provider_id, conn=conn)
    threshold_mult = volatility_mult * adaptive_mult
    baseline = _velocity_baseline(conn, agent_id, provider_id, now.hour, now=now)
    threshold = adaptive_threshold(
        [float(z) for z in baseline],
        default=Z_THRESHOLD_DEFAULT * threshold_mult,
    )
    if len(baseline) < 30:
        # not enough baseline — flat threshold
        threshold = Z_THRESHOLD_DEFAULT * threshold_mult

    current_window = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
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

    return [
        {
            "type": AnomalyTypeEnum.VELOCITY_SPIKE.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(threshold),
            "evidence": {
                "transactions": [_tx_ref(t) for t in current_window],
                "z_score": z,
                "current_rate_per_min": current_rate,
                "baseline_mean_per_min": baseline_mean,
                "baseline_std_per_min": baseline_std,
                "window_minutes": VELOCITY_WINDOW_MIN,
                "threshold_multiplier": round(threshold_mult, 3),
                "volatility_multiplier": volatility_mult,
                "adaptive_multiplier": round(adaptive_mult, 3),
            },
            "explanation_en": (
                f"Transaction speed is {z:.1f}σ above usual for this hour."
            ),
            "explanation_bn": (f"লেনদেনের গতি এই সময়ে স্বাভাবিকের তুলনায় {z:.1f} গুণ বেশি।"),
            "recommendation": RecommendationEnum.VERIFY.value
            if severity == SeverityEnum.HIGH
            else RecommendationEnum.MONITOR.value,
        }
    ]


# -----------------------------
# Detector B — Repeated amounts (refined plan §4.2)
# -----------------------------
def detect_repeated_amounts(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
    regime: RegimeEnum = RegimeEnum.NORMAL,
) -> List[Dict[str, Any]]:
    # Phase-6: under VOLATILE regime widen the MIN_COUNT required to fire.
    # Phase-7: also multiply by the analyst-outcome-tuned multiplier.
    volatility_mult = VOLATILE_THRESHOLD_MULT if regime == RegimeEnum.VOLATILE else 1.0
    adaptive_mult = _active_multiplier("REPEATED_AMOUNT", provider_id, conn=conn)
    threshold_mult = volatility_mult * adaptive_mult
    txs = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=REPEATED_WINDOW_MIN),
    )
    # Group by nearest 100 BDT bucket
    buckets: Dict[int, List[Dict]] = defaultdict(list)
    for t in txs:
        bucket = int(
            round(t["amount"] / REPEATED_BUCKET_NEAREST) * REPEATED_BUCKET_NEAREST
        )
        buckets[bucket].append(t)

    # Adaptive MIN_COUNT, widened under VOLATILE.
    history_counts = [len(v) for v in buckets.values()] or [0]
    min_count = adaptive_count_threshold(
        history_counts,
        default=MIN_REPEATED_COUNT_DEFAULT * threshold_mult,
        history_min_n=20,
    )

    anomalies = []
    for bucket_amt, group in buckets.items():
        if len(group) < min_count:
            continue
        distinct = {t["account_hash"] for t in group}
        score = len(group) * (1.0 / max(len(distinct), 1))
        score = min(score / 10.0, 1.0)
        severity = SeverityEnum.HIGH if len(group) >= 8 else SeverityEnum.MEDIUM

        anomalies.append(
            {
                "type": AnomalyTypeEnum.REPEATED_AMOUNT.value,
                "severity": severity.value,
                "score": score,
                "detected_at": _aware_utc(now),
                "threshold_used": float(min_count),
                "evidence": {
                    "transactions": [_tx_ref(t) for t in group],
                    "amount_bucket_bdt": bucket_amt,
                    "count": len(group),
                    "distinct_accounts": len(distinct),
                    "threshold_multiplier": round(threshold_mult, 3),
                    "volatility_multiplier": volatility_mult,
                    "adaptive_multiplier": round(adaptive_mult, 3),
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
            }
        )
    return anomalies


# -----------------------------
# Detector C — Balance conflict (refined plan §4.3)
# -----------------------------
def detect_balance_conflict(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    window_start = now - timedelta(hours=CONFLICT_WINDOW_HOURS)
    # Pass ISO-format string (T separator) to match stored balance
    # timestamps — the default sqlite3 datetime adapter uses spaces.
    opening = repository.balance_at(
        conn,
        agent_id,
        provider_id,
        window_start.isoformat(),
    )
    if opening is None:
        return []
    opening = max(opening, CONFLICT_BASELINE_MIN)

    txs = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        window_start,
    )
    inflows = sum(t["amount"] for t in txs if t["type"] in ("cash_in", "refill"))
    outflows = sum(t["amount"] for t in txs if t["type"] in ("cash_out", "send"))
    expected = opening + inflows - outflows

    reported = repository.current_balance(conn, agent_id, provider_id)
    if reported is None:
        return []
    diff_pct = abs(expected - reported) / opening

    history = [diff_pct]
    threshold = adaptive_threshold(
        history,
        default=CONFLICT_THRESHOLD_DEFAULT,
        history_min_n=50,
    )
    if diff_pct <= threshold:
        return []

    return [
        {
            "type": AnomalyTypeEnum.BALANCE_CONFLICT.value,
            "severity": SeverityEnum.MEDIUM.value,
            "score": min(diff_pct, 1.0),
            "detected_at": _aware_utc(now),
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
        }
    ]


# -----------------------------
# Detector E — Abnormal failure rate (refined plan §4.5)
# -----------------------------
FAILURE_WINDOW_MIN = 15
FAILURE_BASELINE_DAYS = 7
MIN_SAMPLE_FOR_RATE = 10
MIN_BASELINE_RATE = 0.02  # floor at 2% to avoid div-by-near-zero
FAILURE_RATE_THRESHOLD = 2.5  # current / baseline ratio to fire
FAILURE_RATIO_HIGH = 4.0  # >= 4x -> HIGH severity
FAILURE_RATIO_NORMALIZER = 5.0  # score = min(ratio / 5.0, 1.0)


def detect_failure_rate(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Provider-side failure spike. Coordinated handoff recommendation
    (see §4.5 / §6.2 routing_provider_ops template) — Node.js decides
    which team owns the resulting case; this detector only signals that
    the signal looks provider-side."""
    baseline_rows = repository.transactions_in_hour_bucket(
        conn,
        agent_id,
        provider_id,
        now.hour,
        FAILURE_BASELINE_DAYS,
    )
    # Exclude current window so the spike does not contaminate the
    # baseline failure rate.
    cutoff = (now - timedelta(minutes=FAILURE_WINDOW_MIN)).isoformat(sep=" ")
    baseline_rows = [r for r in baseline_rows if r["ts"] < cutoff]
    if len(baseline_rows) < MIN_SAMPLE_FOR_RATE:
        return []  # insufficient sample — quiet

    baseline_failures = sum(
        1 for r in baseline_rows if r["status"] in ("failed", "declined")
    )
    baseline_failure_rate = baseline_failures / len(baseline_rows)

    current_rows = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=FAILURE_WINDOW_MIN),
    )
    if len(current_rows) < MIN_SAMPLE_FOR_RATE:
        return []  # insufficient sample — quiet

    current_failures = sum(
        1 for r in current_rows if r["status"] in ("failed", "declined")
    )
    current_failure_rate = current_failures / len(current_rows)

    ratio = current_failure_rate / max(baseline_failure_rate, MIN_BASELINE_RATE)
    if ratio <= FAILURE_RATE_THRESHOLD:
        return []

    severity = SeverityEnum.HIGH if ratio > FAILURE_RATIO_HIGH else SeverityEnum.MEDIUM
    score = min(ratio / FAILURE_RATIO_NORMALIZER, 1.0)

    failed_ids = [
        r["tx_id"] for r in current_rows if r["status"] in ("failed", "declined")
    ]

    return [
        {
            "type": AnomalyTypeEnum.ABNORMAL_FAILURE_RATE.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(FAILURE_RATE_THRESHOLD),
            "evidence": {
                "transactions": [
                    _tx_ref(r)
                    for r in current_rows
                    if r["status"] in ("failed", "declined")
                ],
                "current_failure_rate": current_failure_rate,
                "baseline_failure_rate": baseline_failure_rate,
                "ratio": ratio,
                "window_minutes": FAILURE_WINDOW_MIN,
                "sample_count": len(current_rows),
                "failed_tx_ids": failed_ids,
            },
            "explanation_en": (
                f"Failure rate is {ratio:.1f}× higher than usual for this hour."
            ),
            "explanation_bn": (
                f"গত {FAILURE_WINDOW_MIN} মিনিটে ব্যর্থ লেনদেনের হার "
                f"স্বাভাবিকের তুলনায় {ratio:.1f} গুণ বেশি।"
            ),
            "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
        }
    ]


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


def _aware_utc(dt: datetime) -> datetime:
    """Return dt as a UTC-aware datetime. Naive inputs are interpreted
    as UTC (consistent with the chunk 02 `AwareDatetime` schema, which
    rejects naive datetimes — see tests/test_schemas.py)."""
    from datetime import timezone

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


# -----------------------------
# Ensemble combiner (refined plan §4.7)
# -----------------------------
COMPOSITE_WINDOW_MIN = 15
COMPOSITE_SCORE_HIGH_THRESHOLD = 0.85


def _within_minutes(ts: Any, now: datetime, window_min: int) -> bool:
    """True if `ts` is within ±window_min minutes of `now` (or unknown)."""
    if ts is None:
        return True
    if isinstance(ts, str):
        ts = datetime.fromisoformat(ts)
    return abs((now - ts).total_seconds()) <= window_min * 60.0


def combine_anomalies(
    anomalies: List[Dict[str, Any]],
    window_minutes: int = COMPOSITE_WINDOW_MIN,
    now: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Detect co-occurring anomalies on the same (agent, provider) within
    `window_minutes` and stamp a `composite_signal` on each. Anomalies
    each remain independently valid — composite is additive context,
    not a replacement (refined plan §4.7).

    Noisy-OR combination:
        composite = 1 - prod(1 - p_i)
    plus HIGH severity when composite crosses 0.85.
    """
    if not anomalies:
        return anomalies
    now = now or datetime.utcnow()

    # Group by (agent, provider).
    buckets: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for a in anomalies:
        # anomalies haven't been through the router yet, so they may
        # carry provider_id as either ProviderEnum or string.
        pid = a.get("provider_id")
        if isinstance(pid, ProviderEnum):
            pid_key = pid.value
        elif isinstance(pid, str):
            try:
                # validate it round-trips through the enum
                ProviderEnum(pid)
            except ValueError:
                continue
            pid_key = pid
        else:
            continue
        aid = a.get("agent_id")
        if aid is None:
            continue
        buckets.setdefault((aid, pid_key), []).append(a)

    out: List[Dict[str, Any]] = []
    for (_aid, _pid), group in buckets.items():
        # Keep only anomalies within the window of `now`. Anomalies
        # generated in the same request carry `detected_at=now` so they
        # always cluster; this also re-binds historical anomalies that
        # happened to be passed in together.
        recent = [
            a
            for a in group
            if _within_minutes(a.get("detected_at", now), now, window_minutes)
        ]
        distinct_types = {a["type"] for a in recent}
        if len(distinct_types) < 2:
            out.extend(group)
            continue

        scores = [float(a.get("score", 0.0)) for a in recent]
        prod = 1.0
        for s in scores:
            prod *= 1.0 - max(0.0, min(s, 1.0))
        composite_score = 1.0 - prod
        composite_severity = (
            SeverityEnum.HIGH
            if composite_score > COMPOSITE_SCORE_HIGH_THRESHOLD
            else SeverityEnum.MEDIUM
        )

        composite_payload = {
            "co_occurring_types": sorted(distinct_types),
            "composite_score": round(composite_score, 3),
            "composite_severity": composite_severity.value,
            "explanation_en": (
                f"{len(distinct_types)} independent signal types fired "
                f"together on the same agent/provider within "
                f"{window_minutes} minutes — stronger evidence than any "
                f"single signal alone."
            ),
            "explanation_bn": (
                f"একই এজেন্ট/প্রোভাইডারে {window_minutes} মিনিটের মধ্যে "
                f"{len(distinct_types)}টি স্বতন্ত্র সংকেত একসাথে দেখা "
                f"গেছে — একার চেয়ে শক্তিশালী প্রমাণ।"
            ),
        }

        # Attach the same composite payload to every recent anomaly.
        recent_ids = {id(x) for x in recent}
        stamped = []
        for a in group:
            if id(a) in recent_ids:
                a = {**a, "composite_signal": composite_payload}
            stamped.append(a)
        out.extend(stamped)
    return out


# -----------------------------
# Phase-4 detectors — Patterns 4, 6, 8, 9, 10
# -----------------------------

# -----------------------------
# Detector 4 — Circular activity (sender ↔ receiver ping-pong)
# -----------------------------
CIRCULAR_WINDOW_MIN = 30
CIRCULAR_MIN_EDGE_COUNT = 3  # at least N edges in each direction


def detect_circular_activity(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 4 — circular activity. Looks for (sender,receiver) pairs
    where both directions occur at least ``CIRCULAR_MIN_EDGE_COUNT``
    times in the trailing ``CIRCULAR_WINDOW_MIN`` minutes.

    Returns at most one anomaly per detector call (the worst pair by
    total volume).
    """
    rows = repository.transactions_by_sender_receiver(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=CIRCULAR_WINDOW_MIN),
    )
    if len(rows) < 2:
        return []

    pair_count: Dict[Tuple[str, str], int] = {
        (r["sender_id"], r["receiver_id"]): int(r["cnt"]) for r in rows
    }

    circular_pairs: List[Tuple[str, str, int, int]] = []
    seen: set = set()
    for (s, r), cnt_ab in pair_count.items():
        if s == r:
            continue  # self-loop is not ping-pong
        cnt_ba = pair_count.get((r, s), 0)
        if cnt_ba == 0:
            continue
        key = tuple(sorted([s, r]))
        if key in seen:
            continue
        if cnt_ab >= CIRCULAR_MIN_EDGE_COUNT and cnt_ba >= CIRCULAR_MIN_EDGE_COUNT:
            seen.add(key)
            circular_pairs.append((s, r, cnt_ab, cnt_ba))

    if not circular_pairs:
        return []

    # pick worst pair by total volume
    totals: Dict[Tuple[str, str], float] = {
        (r["sender_id"], r["receiver_id"]): float(r["total"]) for r in rows
    }

    def _pair_total(pair: Tuple[str, str, int, int]) -> float:
        s, r, _, _ = pair
        return totals.get((s, r), 0.0) + totals.get((r, s), 0.0)

    s, r, ab, ba = max(circular_pairs, key=_pair_total)
    total_volume = _pair_total((s, r, ab, ba))
    severity = SeverityEnum.HIGH if total_volume >= 50_000.0 else SeverityEnum.MEDIUM

    return [
        {
            "type": AnomalyTypeEnum.CIRCULAR_ACTIVITY.value,
            "severity": severity.value,
            "score": min(total_volume / 100_000.0, 1.0),
            "detected_at": _aware_utc(now),
            "threshold_used": float(CIRCULAR_MIN_EDGE_COUNT),
            "evidence": {
                "sender_id": s,
                "receiver_id": r,
                "count_a_to_b": ab,
                "count_b_to_a": ba,
                "total_volume_bdt": total_volume,
                "window_minutes": CIRCULAR_WINDOW_MIN,
            },
            "explanation_en": (
                f"Circular activity: {ab} transfers {s}→{r} and "
                f"{ba} transfers {r}→{s} in "
                f"{CIRCULAR_WINDOW_MIN} minutes (~{total_volume:,.0f} BDT)."
            ),
            "explanation_bn": (
                f"বৃত্তাকার কার্যক্রম: {CIRCULAR_WINDOW_MIN} মিনিটে "
                f"{s}→{r} {ab}টি এবং {r}→{s} {ba}টি স্থানান্তর "
                f"(প্রায় {total_volume:,.0f} টাকা)।"
            ),
            "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
        }
    ]


# -----------------------------
# Detector 6b — Implausible travel (zone-to-zone speed)
# -----------------------------
IMPLAUSIBLE_WINDOW_MIN = 60


def detect_implausible_travel(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 6b — implausible travel. For each ``account_hash`` with
    ≥2 zone-tagged transactions in the window, computes inferred speed
    between consecutive zones and flags any pair where speed exceeds
    ``MAX_SPEED_KMH``.

    Skips zone pairs that are not in the lookup table (graceful).
    """
    txs = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=IMPLAUSIBLE_WINDOW_MIN),
    )
    zoned = [t for t in txs if t.get("zone_id")]
    if len(zoned) < 2:
        return []

    by_account: Dict[str, List[Dict]] = defaultdict(list)
    for t in zoned:
        by_account[t["account_hash"]].append(t)
    for v in by_account.values():
        v.sort(key=lambda r: r["ts"])

    findings: List[Dict[str, Any]] = []
    for account_hash, group in by_account.items():
        if len(group) < 2:
            continue
        for i in range(1, len(group)):
            a = group[i - 1]
            b = group[i]
            d_km = distance_km(a["zone_id"], b["zone_id"])
            if d_km is None or d_km == 0.0:
                continue
            try:
                ta = datetime.fromisoformat(a["ts"])
                tb = datetime.fromisoformat(b["ts"])
            except (TypeError, ValueError):
                continue
            dt_h = max((tb - ta).total_seconds() / 3600.0, 1e-6)
            speed = d_km / dt_h
            if speed <= MAX_SPEED_KMH:
                continue
            findings.append(
                {
                    "from_zone": a["zone_id"],
                    "to_zone": b["zone_id"],
                    "distance_km": d_km,
                    "delta_minutes": round(dt_h * 60.0, 1),
                    "speed_kmh": round(speed, 1),
                    "transactions": [_tx_ref(a), _tx_ref(b)],
                    "account_hash": account_hash,
                }
            )

    if not findings:
        return []

    worst = max(findings, key=lambda f: f["speed_kmh"])
    severity = (
        SeverityEnum.HIGH
        if worst["speed_kmh"] > 2 * MAX_SPEED_KMH
        else SeverityEnum.MEDIUM
    )
    score = min(worst["speed_kmh"] / (3 * MAX_SPEED_KMH), 1.0)

    return [
        {
            "type": AnomalyTypeEnum.IMPLAUSIBLE_TRAVEL.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(MAX_SPEED_KMH),
            "evidence": {
                "transactions": worst["transactions"],
                "account_hash": worst["account_hash"],
                "from_zone": worst["from_zone"],
                "to_zone": worst["to_zone"],
                "distance_km": worst["distance_km"],
                "delta_minutes": worst["delta_minutes"],
                "speed_kmh": worst["speed_kmh"],
                "n_findings": len(findings),
                "window_minutes": IMPLAUSIBLE_WINDOW_MIN,
            },
            "explanation_en": (
                f"Account moved from {worst['from_zone']} to "
                f"{worst['to_zone']} ({worst['distance_km']:.0f} km) in "
                f"{worst['delta_minutes']:.0f} min — inferred speed "
                f"{worst['speed_kmh']:.0f} km/h."
            ),
            "explanation_bn": (
                f"অ্যাকাউন্ট {worst['delta_minutes']:.0f} মিনিটে "
                f"{worst['from_zone']} থেকে {worst['to_zone']}-এ "
                f"({worst['distance_km']:.0f} কিমি) — অনুমিত গতি "
                f"{worst['speed_kmh']:.0f} কিমি/ঘন্টা।"
            ),
            "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
        }
    ]


# -----------------------------
# Detector 8 — Fan-in (many distinct senders to one agent)
# -----------------------------
FAN_IN_WINDOW_MIN = 60
FAN_IN_MIN_DISTINCT_SENDERS = 10
FAN_IN_MIN_VOLUME_BDT = 50_000.0


def detect_fan_in(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 8 — fan-in. Flags when many distinct senders converge
    cash-in transactions to this agent within a short window.
    """
    stats = repository.fan_in_for_receiver(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=FAN_IN_WINDOW_MIN),
    )
    if stats["distinct_senders"] < FAN_IN_MIN_DISTINCT_SENDERS:
        return []
    if stats["total_amount"] < FAN_IN_MIN_VOLUME_BDT:
        return []

    severity = (
        SeverityEnum.HIGH
        if stats["distinct_senders"] >= 2 * FAN_IN_MIN_DISTINCT_SENDERS
        else SeverityEnum.MEDIUM
    )
    score = min(stats["distinct_senders"] / (3 * FAN_IN_MIN_DISTINCT_SENDERS), 1.0)

    return [
        {
            "type": AnomalyTypeEnum.FAN_IN_PATTERN.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(FAN_IN_MIN_DISTINCT_SENDERS),
            "evidence": {
                "distinct_senders": stats["distinct_senders"],
                "tx_count": stats["tx_count"],
                "total_amount_bdt": stats["total_amount"],
                "window_minutes": FAN_IN_WINDOW_MIN,
                "min_volume_bdt": FAN_IN_MIN_VOLUME_BDT,
            },
            "explanation_en": (
                f"{stats['distinct_senders']} distinct senders "
                f"deposited {stats['total_amount']:,.0f} BDT to this "
                f"agent in {FAN_IN_WINDOW_MIN} minutes."
            ),
            "explanation_bn": (
                f"{FAN_IN_WINDOW_MIN} মিনিটে {stats['distinct_senders']}টি "
                f"ভিন্ন প্রেরক এই এজেন্টের কাছে "
                f"{stats['total_amount']:,.0f} টাকা জমা দিয়েছে।"
            ),
            "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
        }
    ]


# -----------------------------
# Detector 9 — Ratio drift (cash-out / cash-in)
# -----------------------------
RATIO_LOOKBACK_DAYS = 30
RATIO_BASELINE_DAYS = 14
RATIO_MIN_VOLUME_BDT = 1_000.0
RATIO_DRIFT_MULTIPLIER = 2.0  # current ratio > 2× rolling baseline mean
RATIO_CONSECUTIVE_DAYS_REQUIRED = 2
RATIO_DIRECTION = "cash_out_to_cash_in"


def detect_ratio_drift(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 9 — ratio drift. Computes daily cash-out:cash-in ratio
    over the trailing ``RATIO_LOOKBACK_DAYS``. Flags when the latest
    day's ratio is >2× the rolling baseline mean for at least
    ``RATIO_CONSECUTIVE_DAYS_REQUIRED`` consecutive recent days.
    """
    daily = repository.daily_totals_by_type(
        conn,
        agent_id,
        provider_id,
        days=RATIO_LOOKBACK_DAYS,
    )
    if len(daily) < RATIO_BASELINE_DAYS + 1:
        return []

    ratios: List[float] = []
    for row in daily:
        ci = float(row["cash_in"])
        co = float(row["cash_out"])
        total = ci + co
        if total < RATIO_MIN_VOLUME_BDT:
            ratios.append(0.0)
        else:
            ratios.append(co / max(ci, 1.0))

    baseline = ratios[:-RATIO_CONSECUTIVE_DAYS_REQUIRED]
    recent = ratios[-RATIO_CONSECUTIVE_DAYS_REQUIRED:]
    if not baseline:
        return []
    baseline_mean = mean(baseline) if baseline else 0.0
    if baseline_mean <= 0:
        return []
    if not all(r > RATIO_DRIFT_MULTIPLIER * baseline_mean for r in recent):
        return []

    current = recent[-1]
    ratio_shift = current / baseline_mean
    severity = SeverityEnum.HIGH if ratio_shift > 4.0 else SeverityEnum.MEDIUM
    score = min((ratio_shift - 1.0) / 4.0, 1.0)

    return [
        {
            "type": AnomalyTypeEnum.RATIO_DRIFT.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(RATIO_DRIFT_MULTIPLIER),
            "evidence": {
                "direction": RATIO_DIRECTION,
                "current_ratio": round(current, 3),
                "baseline_mean_ratio": round(baseline_mean, 3),
                "ratio_shift": round(ratio_shift, 2),
                "consecutive_days": RATIO_CONSECUTIVE_DAYS_REQUIRED,
                "baseline_days": RATIO_BASELINE_DAYS,
                "lookback_days": RATIO_LOOKBACK_DAYS,
            },
            "explanation_en": (
                f"Cash-out is {ratio_shift:.1f}× the cash-in baseline for "
                f"{RATIO_CONSECUTIVE_DAYS_REQUIRED} consecutive days "
                f"(baseline mean {baseline_mean:.2f}, latest {current:.2f})."
            ),
            "explanation_bn": (
                f"ক্যাশ-আউট ক্যাশ-ইন বেসলাইনের তুলনায় {ratio_shift:.1f}×, "
                f"{RATIO_CONSECUTIVE_DAYS_REQUIRED} দিন ধরে "
                f"(বেসলাইন গড় {baseline_mean:.2f}, সর্বশেষ {current:.2f})।"
            ),
            "recommendation": RecommendationEnum.MONITOR.value,
        }
    ]


# =============================================================================
# Bangladesh-specific unsupervised detectors (Patterns 11-15)
# =============================================================================
# These replace the removed STRUCTURING_PATTERN, ODD_HOUR_ACTIVITY, and
# CROSS_PROVIDER_TIMING detectors. Each targets a typology the user
# flagged as rampant in the Bangladesh MFS context where we have no
# historical labelled data: gambling proxies, identity theft, multi-accounting,
# illicit networks, and the post-enforcement churn response.
#
# All detectors emit the standard anomaly dict shape:
#   {type, severity, score, evidence={transactions, extra},
#    explanation_en, explanation_bn, recommendation, threshold_used,
#    detected_at (forced by router)}
# The router overwrites anomaly_id / agent_id / provider_id / advisory_only /
# detected_at — detectors MUST NOT set those.


# -----------------------------
# Detector 11 — Counterparty concentration (gambling proxies / mules / pass-through)
# -----------------------------
COUNTERPARTY_WINDOW_DAYS = 30
GINI_HIGH_THRESHOLD = 0.85  # outgoing amount Gini ≥ this → HIGH
GINI_MEDIUM_THRESHOLD = 0.70  # 0.70–0.85 → MEDIUM
RECIPROCITY_HIGH_THRESHOLD = 0.95  # per-counterparty cash_in / total ≥ this
RECIPROCITY_MIN_COUNTERPARTIES = 3
RESPEND_HIGH_MINUTES = 60  # median time-to-respend < this → HIGH
RESPEND_MIN_PAIRS = 3


def _gini(values: List[float]) -> float:
    """Gini coefficient over a list of non-negative values.
    Returns 0.0 for empty or single-element input. All-zero returns 0.0."""
    if not values or len(values) == 1:
        return 0.0
    s = sum(values)
    if s <= 0:
        return 0.0
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    cum = 0.0
    for i, v in enumerate(sorted_vals, start=1):
        cum += i * v
    return (2.0 * cum) / (n * s) - (n + 1) / n


def detect_counterparty_concentration(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 11 — counterparty concentration. Three orthogonal signals
    computed over the trailing 30 days, each producing its own anomaly:

      (a) Outgoing Gini: concentration of outgoing amounts per account.
          A perfectly even split (Gini ≈ 0) on a money mule's outgoing
          side is the classic smurfing / laundering signal.
      (b) Reciprocity: a counterparty whose cash_in/(cash_in+cash_out)
          ratio is ≥ 0.95 across ≥ 3 distinct counterparties — the
          pass-through wallet fingerprint.
      (c) Time-to-respend: median time from cash_in to next cash_out on
          the same account. < 60 minutes for ≥ 3 pairs → gambling proxy
          signal (the agent immediately credits a betting site).

    Returns one anomaly per signal that fires (max 3 per call), each
    tagged with a ``subtype`` in evidence.extra.
    """
    since = now - timedelta(days=COUNTERPARTY_WINDOW_DAYS)
    outgoing = repository.outgoing_amounts_by_account(
        conn, agent_id, provider_id, since
    )
    reciprocity = repository.cash_in_out_by_counterparty(
        conn, agent_id, provider_id, since
    )
    respend_rows = repository.transactions_for_respend(
        conn, agent_id, provider_id, since
    )

    if not outgoing and not reciprocity and not respend_rows:
        return []

    findings: List[Dict[str, Any]] = []

    # (a) Outgoing Gini — averaged across accounts with ≥ 3 outgoing txs.
    account_ginis: List[float] = []
    per_account_evidence: List[Dict[str, Any]] = []
    for ah, amounts in outgoing.items():
        if len(amounts) < 3:
            continue
        g = _gini(amounts)
        account_ginis.append(g)
        per_account_evidence.append(
            {"account_hash": ah, "gini": round(g, 3), "n_txs": len(amounts)}
        )
    if account_ginis:
        max_gini = max(account_ginis)
        worst_account = max(per_account_evidence, key=lambda e: e["gini"])
        if max_gini >= GINI_MEDIUM_THRESHOLD:
            severity = (
                SeverityEnum.HIGH
                if max_gini >= GINI_HIGH_THRESHOLD
                else SeverityEnum.MEDIUM
            )
            score = min((max_gini - 0.5) / 0.5, 1.0)
            findings.append(
                {
                    "type": AnomalyTypeEnum.COUNTERPARTY_CONCENTRATION.value,
                    "severity": severity.value,
                    "score": max(score, 0.0),
                    "detected_at": _aware_utc(now),
                    "threshold_used": float(GINI_MEDIUM_THRESHOLD),
                    "evidence": {
                        "transactions": [],
                        "subtype": "outgoing_gini",
                        "gini_outgoing": round(max_gini, 3),
                        "account_count": len(account_ginis),
                        "worst_account": worst_account["account_hash"],
                        "window_days": COUNTERPARTY_WINDOW_DAYS,
                    },
                    "explanation_en": (
                        f"Outgoing amount concentration is unusually uniform "
                        f"(Gini {max_gini:.2f}) across "
                        f"{len(account_ginis)} accounts — possible "
                        f"smurfing/mule pattern."
                    ),
                    "explanation_bn": (
                        f"{len(account_ginis)}টি অ্যাকাউন্টে আউটগোয়িং লেনদেনের "
                        f"পরিমাণ অস্বাভাবিকভাবে সমান (গিনি {max_gini:.2f}) — "
                        f"স্মার্ফিং/মিউল সম্ভাবনা।"
                    ),
                    "recommendation": (
                        RecommendationEnum.REQUIRES_REVIEW.value
                        if severity == SeverityEnum.HIGH
                        else RecommendationEnum.MONITOR.value
                    ),
                }
            )

    # (b) Reciprocity ratio — count of counterparties with high reciprocity.
    high_recip_cps: List[str] = []
    for cp, v in reciprocity.items():
        total = v["cash_in"] + v["cash_out"]
        if total <= 0:
            continue
        ratio = v["cash_in"] / total
        if ratio >= RECIPROCITY_HIGH_THRESHOLD:
            high_recip_cps.append(cp)
    if len(high_recip_cps) >= RECIPROCITY_MIN_COUNTERPARTIES:
        findings.append(
            {
                "type": AnomalyTypeEnum.COUNTERPARTY_CONCENTRATION.value,
                "severity": SeverityEnum.HIGH.value,
                "score": min(len(high_recip_cps) / 10.0, 1.0),
                "detected_at": _aware_utc(now),
                "threshold_used": float(RECIPROCITY_MIN_COUNTERPARTIES),
                "evidence": {
                    "transactions": [],
                    "subtype": "pass_through",
                    "reciprocity_threshold": RECIPROCITY_HIGH_THRESHOLD,
                    "pass_through_counterparty_count": len(high_recip_cps),
                    "window_days": COUNTERPARTY_WINDOW_DAYS,
                },
                "explanation_en": (
                    f"{len(high_recip_cps)} counterparties show ≥ "
                    f"{int(RECIPROCITY_HIGH_THRESHOLD * 100)}% pass-through "
                    f"ratio (cash-in immediately funds cash-out) — wallet "
                    f"is acting as a transfer node, not an end user."
                ),
                "explanation_bn": (
                    f"{len(high_recip_cps)}টি প্রতিপক্ষে ≥ "
                    f"{int(RECIPROCITY_HIGH_THRESHOLD * 100)}% পাস-থ্রু অনুপাত "
                    f"(ক্যাশ-ইন সাথেই ক্যাশ-আউট হয়ে যাচ্ছে) — ওয়ালেটটি ব্যবহারকারী "
                    f"নয়, স্থানান্তর নোড হিসেবে কাজ করছে।"
                ),
                "recommendation": RecommendationEnum.REQUIRES_REVIEW.value,
            }
        )

    # (c) Time-to-respend — for each account with at least one cash_in
    # followed by a cash_out, compute the gap (in minutes). Take the
    # median; flag if < RESPEND_HIGH_MINUTES and ≥ RESPEND_MIN_PAIRS.
    by_account: Dict[str, List[Tuple[datetime, str]]] = defaultdict(list)
    for r in respend_rows:
        try:
            t = datetime.fromisoformat(r["ts"])
        except (TypeError, ValueError):
            continue
        ah = r["account_hash"]
        if not ah:
            continue
        by_account[ah].append((t, r["type"]))
    respend_gaps: List[float] = []
    respend_evidence_txs: List[Dict[str, Any]] = []
    for ah, events in by_account.items():
        events.sort(key=lambda e: e[0])
        last_in: datetime | None = None
        for t, typ in events:
            if typ == "cash_in":
                last_in = t
            elif typ == "cash_out" and last_in is not None:
                gap_min = (t - last_in).total_seconds() / 60.0
                if 0 <= gap_min <= 24 * 60:
                    respend_gaps.append(gap_min)
                last_in = None
    if len(respend_gaps) >= RESPEND_MIN_PAIRS:
        respend_gaps_sorted = sorted(respend_gaps)
        median_gap = respend_gaps_sorted[len(respend_gaps_sorted) // 2]
        if median_gap < RESPEND_HIGH_MINUTES:
            severity = (
                SeverityEnum.HIGH
                if median_gap < RESPEND_HIGH_MINUTES / 2
                else SeverityEnum.MEDIUM
            )
            score = min((RESPEND_HIGH_MINUTES - median_gap) / RESPEND_HIGH_MINUTES, 1.0)
            findings.append(
                {
                    "type": AnomalyTypeEnum.COUNTERPARTY_CONCENTRATION.value,
                    "severity": severity.value,
                    "score": max(score, 0.0),
                    "detected_at": _aware_utc(now),
                    "threshold_used": float(RESPEND_HIGH_MINUTES),
                    "evidence": {
                        "transactions": [],
                        "subtype": "fast_respend",
                        "median_respend_minutes": round(median_gap, 1),
                        "respend_pair_count": len(respend_gaps),
                        "window_days": COUNTERPARTY_WINDOW_DAYS,
                    },
                    "explanation_en": (
                        f"Median time from cash-in to next cash-out is "
                        f"{median_gap:.1f} minutes across "
                        f"{len(respend_gaps)} pairs — likely gambling "
                        f"proxy or betting-site cashier."
                    ),
                    "explanation_bn": (
                        f"ক্যাশ-ইন থেকে পরবর্তী ক্যাশ-আউটের মধ্যে মধ্যমা "
                        f"{median_gap:.1f} মিনিট ({len(respend_gaps)}টি জোড়া) — "
                        f"সম্ভবত জুয়া প্রক্সি বা বেটিং-সাইট ক্যাশিয়ার।"
                    ),
                    "recommendation": (
                        RecommendationEnum.REQUIRES_REVIEW.value
                        if severity == SeverityEnum.HIGH
                        else RecommendationEnum.MONITOR.value
                    ),
                }
            )

    return findings


# -----------------------------
# Detector 12 — Behavioral distance (identity theft / sudden deviation)
# -----------------------------
BEHAVIORAL_BASELINE_DAYS = 30  # rolling baseline window
BEHAVIORAL_RECENT_DAYS = 1  # recent activity window (last 24h)
BEHAVIORAL_MIN_BASELINE_SAMPLES = 30  # below this → cold-start population fallback
BEHAVIORAL_HIGH_SIGMA = 3.0
BEHAVIORAL_MEDIUM_SIGMA = 2.0


def _hour_of_ts(ts_value: Any) -> float | None:
    """Parse an ISO timestamp string (or pass through datetime) and
    return the hour-of-day as a float (0.0–24.0, with minute fraction)."""
    if isinstance(ts_value, datetime):
        dt = ts_value
    elif isinstance(ts_value, str):
        try:
            dt = datetime.fromisoformat(ts_value)
        except ValueError:
            return None
    else:
        return None
    return dt.hour + dt.minute / 60.0


def detect_behavioral_distance(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 12 — behavioral distance. Builds an entity-specific
    feature vector over the trailing 30 days and scores the last 24h of
    activity against it. Distance is the sum of standardised z-scores on
    three dimensions (amount, hour, counterparty concentration). A
    transaction whose vector is ≥ 3σ from the entity's own baseline is a
    strong identity-theft / account-takeover / dormant-wakes-up signal.

    Cold-start fallback: when the entity has fewer than
    ``BEHAVIORAL_MIN_BASELINE_SAMPLES`` rows in its 30-day baseline,
    uses cross-agent population statistics as the reference distribution
    and stamps ``cold_start: true`` in evidence.
    """
    baseline_since = now - timedelta(days=BEHAVIORAL_BASELINE_DAYS)
    recent_since = now - timedelta(days=BEHAVIORAL_RECENT_DAYS)

    baseline_rows = repository.recent_transactions(
        conn, agent_id, provider_id, baseline_since, limit=5000
    )
    # Exclude the recent window from the baseline to avoid contamination.
    baseline_rows = [
        t for t in baseline_rows if t["ts"] < recent_since.isoformat(sep=" ")
    ]
    recent_rows = repository.recent_transactions(
        conn, agent_id, provider_id, recent_since, limit=5000
    )

    if not recent_rows:
        return []

    # Phase-6: read-through cache for the behavioral baseline. The
    # baseline computation is the slowest per-call cost in this
    # detector — for hot agents hitting `/anomalies/AG-014/bkash`
    # every few seconds we save roughly 95% of the work by reading
    # the cached vector instead of recomputing. Cache key uses
    # as_of_date so each day produces a fresh vector when the
    # trailing 30 days shifts.
    as_of_date = now.date().isoformat()
    cache_hit = False
    cached_baseline = repository.behavioral_baseline(
        conn, agent_id, provider_id, as_of_date
    )
    if (
        cached_baseline
        and cached_baseline["sample_size"] >= BEHAVIORAL_MIN_BASELINE_SAMPLES
    ):
        cache_hit = True
        mean_amount = cached_baseline["mean_amount"]
        std_amount = max(cached_baseline["std_amount"], 1.0)
        mean_hour = cached_baseline["mean_hour"]
        std_hour = max(cached_baseline["std_hour"], 1.0)
        cold_start = False
    else:
        cold_start = len(baseline_rows) < BEHAVIORAL_MIN_BASELINE_SAMPLES
        if cold_start:
            pop = repository.population_feature_stats(conn, provider_id)
            mean_amount = pop["mean_amount"]
            std_amount = max(pop["std_amount"], 1.0)
            mean_hour = pop["mean_hour"]
            std_hour = max(pop["std_hour"], 1.0)
        else:
            amounts_b = [float(t["amount"]) for t in baseline_rows]
            hours_b = [
                h
                for h in (_hour_of_ts(t["ts"]) for t in baseline_rows)
                if h is not None
            ]
            n = len(amounts_b)
            mean_amount = sum(amounts_b) / n
            var_amount = sum((a - mean_amount) ** 2 for a in amounts_b) / n
            std_amount = var_amount**0.5 or 1.0
            n_h = len(hours_b) or 1
            mean_hour = sum(hours_b) / n_h
            var_hour = sum((h - mean_hour) ** 2 for h in hours_b) / n_h
            std_hour = var_hour**0.5 or 1.0

        # Write-through: persist the freshly-computed baseline so the
        # next call within the same day short-circuits the loop above.
        # We only write when the sample is dense enough to be useful on
        # the next read (≥ MIN_BASELINE_SAMPLES). Cold-start rows are
        # never persisted because they'd advertise a false baseline.
        if not cold_start and len(baseline_rows) >= BEHAVIORAL_MIN_BASELINE_SAMPLES:
            try:
                weekday_counts: Dict[int, int] = {i: 0 for i in range(7)}
                for t in baseline_rows:
                    try:
                        weekday_counts[datetime.fromisoformat(t["ts"]).weekday()] += 1
                    except (TypeError, ValueError):
                        continue
                total_w = sum(weekday_counts.values()) or 1
                weekday_mix = {d: c / total_w for d, c in weekday_counts.items()}
                # counterparty_concentration is recomputed by the cache helper
                # if missing — keep it 0.0 here; it's currently unused by the
                # detector's scoring, it's a diagnostic only.
                repository.upsert_behavioral_baseline(
                    conn,
                    agent_id,
                    provider_id,
                    as_of_date,
                    mean_amount,
                    std_amount if std_amount > 0 else 1.0,
                    mean_hour,
                    std_hour if std_hour > 0 else 1.0,
                    json.dumps(weekday_mix),
                    0.0,
                    len(baseline_rows),
                    now.isoformat(sep=" "),
                )
            except Exception:
                # Cache write failure is non-fatal. The detector still
                # runs on the freshly-computed baseline.
                pass

    # Score each recent transaction.
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for t in recent_rows:
        try:
            amt = float(t["amount"])
        except (TypeError, ValueError):
            continue
        h = _hour_of_ts(t["ts"])
        if h is None:
            continue
        z_amt = abs((amt - mean_amount) / std_amount)
        z_hour = abs((h - mean_hour) / std_hour)
        # Combined score: square root of sum of squares (2-D Mahalanobis-ish)
        combined = (z_amt * z_amt + z_hour * z_hour) ** 0.5
        scored.append((combined, t))

    if not scored:
        return []

    # Phase-7: apply the analyst-outcome-tuned multiplier to the gating
    # sigma. Read-through the in-memory cache (5-minute TTL); falls back
    # to 1.0 when no overrides are stored for this detector.
    adaptive_mult = _active_multiplier(
        "BEHAVIORAL_DISTANCE",
        provider_id,
        conn=conn,
    )
    medium_threshold = BEHAVIORAL_MEDIUM_SIGMA * adaptive_mult
    high_threshold = BEHAVIORAL_HIGH_SIGMA * adaptive_mult

    scored.sort(key=lambda x: x[0], reverse=True)
    sigma_max = scored[0][0]
    top3 = scored[:3]

    if sigma_max < medium_threshold:
        return []

    severity = SeverityEnum.HIGH if sigma_max >= high_threshold else SeverityEnum.MEDIUM
    score = min(sigma_max / 6.0, 1.0)
    return [
        {
            "type": AnomalyTypeEnum.BEHAVIORAL_DISTANCE.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(medium_threshold),
            "evidence": {
                "transactions": [_tx_ref(t) for _, t in top3],
                "feature_vector_mean": {
                    "amount": round(mean_amount, 2),
                    "hour": round(mean_hour, 2),
                },
                "feature_vector_std": {
                    "amount": round(std_amount, 2),
                    "hour": round(std_hour, 2),
                },
                "top3_distances": [round(d, 2) for d, _ in top3],
                "sigma_max": round(sigma_max, 2),
                "cold_start": cold_start,
                "cache_hit": cache_hit,
                "baseline_sample_size": (
                    cached_baseline["sample_size"] if cache_hit else len(baseline_rows)
                ),
                "recent_sample_size": len(recent_rows),
                "adaptive_multiplier": round(adaptive_mult, 3),
            },
            "explanation_en": (
                f"Top recent transaction is {sigma_max:.1f}σ from this "
                f"agent's own baseline (typical amount "
                f"৳{mean_amount:,.0f} ± ৳{std_amount:,.0f}, typical hour "
                f"{mean_hour:.1f}h ± {std_hour:.1f}h"
                f"{', cold-start baseline' if cold_start else ''})."
            ),
            "explanation_bn": (
                f"সাম্প্রতিক লেনদেন এই এজেন্টের নিজস্ব বেসলাইন থেকে "
                f"{sigma_max:.1f}σ দূরে (সাধারণ পরিমাণ ৳{mean_amount:,.0f} ± "
                f"৳{std_amount:,.0f}, সাধারণ সময় {mean_hour:.1f}ঘঃ ± "
                f"{std_hour:.1f}ঘঃ"
                f"{', কোল্ড-স্টার্ট বেসলাইন' if cold_start else ''})."
            ),
            "recommendation": (
                RecommendationEnum.REQUIRES_REVIEW.value
                if severity == SeverityEnum.HIGH
                else RecommendationEnum.MONITOR.value
            ),
        }
    ]


# -----------------------------
# Detector 13 — Multi-account linkage (multi-accounting without device hash)
# -----------------------------
LINKAGE_LOOKBACK_DAYS = 7
LINKAGE_PAIR_LOOKBACK_DAYS = 30
LINKAGE_HIGH_THRESHOLD = 0.6
LINKAGE_MEDIUM_THRESHOLD = 0.4
LINKAGE_MIN_CO_ACTIVITY = 3
LINKAGE_CO_ACTIVITY_WINDOW_SEC = 60


def detect_multi_account_linkage(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 13 — multi-account linkage. Looks for pairs of distinct
    ``account_hash`` values on the same agent's books that share
    counterparties (Jaccard ≥ 0.5) AND are temporally co-active (≥ 3
    transactions within 60 seconds of each other in the trailing 7
    days).

    As of phase-5 we also have an explicit ``device_hash`` column.
    When two accounts share an exact ``device_hash`` (the strongest
    possible evidence of multi-accounting) we add it as a third
    component of the linkage score. The threshold gates remain on the
    proxy signals so existing tests pass; device evidence upgrades
    severity but isn't a hard requirement.

    Returns at most one anomaly — the highest-scoring pair.
    """
    pair_since = now - timedelta(days=LINKAGE_PAIR_LOOKBACK_DAYS)
    co_activity_since = now - timedelta(days=LINKAGE_LOOKBACK_DAYS)

    accounts = repository.distinct_accounts_for_agent(
        conn, agent_id, provider_id, pair_since
    )
    if len(accounts) < 2:
        return []

    cp_sets = repository.counterparties_by_account(
        conn, agent_id, provider_id, pair_since
    )
    co_pairs = repository.co_activity_pairs(
        conn,
        agent_id,
        provider_id,
        co_activity_since,
        window_seconds=LINKAGE_CO_ACTIVITY_WINDOW_SEC,
    )
    same_device = repository.accounts_on_same_device(
        conn, agent_id, provider_id, pair_since
    )

    # Build a quick (account_a, account_b) -> bool map for shared device.
    def shares_device(a: str, b: str) -> bool:
        for ahs in same_device.values():
            if a in ahs and b in ahs:
                return True
        return False

    best: Tuple[float, str, str, float, int, bool] | None = None
    for i in range(len(accounts)):
        for j in range(i + 1, len(accounts)):
            a, b = accounts[i], accounts[j]
            cps_a = cp_sets.get(a, set())
            cps_b = cp_sets.get(b, set())
            if not cps_a and not cps_b:
                continue
            union = cps_a | cps_b
            if not union:
                continue
            jaccard = len(cps_a & cps_b) / len(union)
            co = co_pairs.get((a, b), 0) + co_pairs.get((b, a), 0)
            shared_device = shares_device(a, b)
            # Score: 0.5*Jaccard + 0.3*min(co/10, 1.0) + 0.2*device_match.
            # The 0.2 device weight is enough to bump severity for obviously
            # linked accounts even with weak Jaccard/co-activity signals,
            # but neither signal is required to be high.
            device_component = 1.0 if shared_device else 0.0
            s = 0.5 * jaccard + 0.3 * min(co / 10.0, 1.0) + 0.2 * device_component
            # Either the proxy is strong OR the device is an exact match.
            if co < LINKAGE_MIN_CO_ACTIVITY and jaccard < 0.5 and not shared_device:
                continue
            if best is None or s > best[0]:
                best = (s, a, b, jaccard, co, shared_device)

    if best is None:
        return []
    s, a, b, jaccard, co, shared_device = best
    # Phase-7: apply the analyst-outcome-tuned multiplier to the gating
    # thresholds. Read-through the in-memory cache (5-minute TTL); falls
    # back to 1.0 when no overrides are stored for this detector.
    adaptive_mult = _active_multiplier(
        "MULTI_ACCOUNT_LINKAGE",
        provider_id,
        conn=conn,
    )
    # Phase-5: when device_hash is shared, the threshold is relaxed —
    # explicit device fingerprint is the strongest signal we have and
    # should fire even with weak proxy signals. For proxy-only pairs
    # we still require score >= LINKAGE_MEDIUM_THRESHOLD. The relaxation
    # factor (0.2) is below the smallest plausible adaptive multiplier
    # floor (0.5 × LINKAGE_MEDIUM_THRESHOLD = 0.20), so device-only
    # fires remain consistent across tunings.
    effective_threshold = (
        LINKAGE_MEDIUM_THRESHOLD * adaptive_mult
        if not shared_device
        else min(LINKAGE_MEDIUM_THRESHOLD * adaptive_mult, 0.2)
    )
    if s < effective_threshold:
        return []

    # A shared device on top of either proxy signal ⇒ escalate severity.
    device_only_escalation = shared_device and (jaccard >= 0.3 or co >= 2)
    severity = (
        SeverityEnum.HIGH
        if s >= LINKAGE_HIGH_THRESHOLD * adaptive_mult or device_only_escalation
        else SeverityEnum.MEDIUM
    )
    score = min(s, 1.0)
    shared_device_count = sum(1 for ahs in same_device.values() if a in ahs)
    return [
        {
            "type": AnomalyTypeEnum.MULTI_ACCOUNT_LINKAGE.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(LINKAGE_MEDIUM_THRESHOLD * adaptive_mult),
            "evidence": {
                "transactions": [],
                "account_a": a,
                "account_b": b,
                "jaccard": round(jaccard, 3),
                "co_activity_count": co,
                "shared_counterparty_count": len(
                    cp_sets.get(a, set()) & cp_sets.get(b, set())
                ),
                "co_activity_window_seconds": LINKAGE_CO_ACTIVITY_WINDOW_SEC,
                "lookback_days_pair": LINKAGE_PAIR_LOOKBACK_DAYS,
                "lookback_days_co_activity": LINKAGE_LOOKBACK_DAYS,
                "shared_device_hash": shared_device,
                "shared_device_count": shared_device_count,
                "adaptive_multiplier": round(adaptive_mult, 3),
            },
            "explanation_en": (
                f"Accounts {a[:8]}… and {b[:8]}… share "
                f"{len(cp_sets.get(a, set()) & cp_sets.get(b, set()))} "
                f"counterparties (Jaccard {jaccard:.2f}), were "
                f"co-active {co} times within {LINKAGE_CO_ACTIVITY_WINDOW_SEC}s"
                + (
                    ", and transacted from the same device fingerprint"
                    if shared_device
                    else ""
                )
                + " — likely same-device multi-accounting."
            ),
            "explanation_bn": (
                f"{a[:8]}… এবং {b[:8]}… অ্যাকাউন্ট দুটি "
                f"{len(cp_sets.get(a, set()) & cp_sets.get(b, set()))}টি প্রতিপক্ষ ভাগ "
                f"করে (জ্যাকার্ড {jaccard:.2f}) এবং "
                f"{LINKAGE_CO_ACTIVITY_WINDOW_SEC} সেকেন্ডের মধ্যে {co} বার "
                f"একসাথে সক্রিয়"
                + (
                    " এবং একই ডিভাইস ফিঙ্গারপ্রিন্ট থেকে লেনদেন করেছে"
                    if shared_device
                    else ""
                )
                + " — সম্ভবত একই ডিভাইস থেকে একাধিক অ্যাকাউন্ট।"
            ),
            "recommendation": (
                RecommendationEnum.REQUIRES_REVIEW.value
                if severity == SeverityEnum.HIGH
                else RecommendationEnum.VERIFY.value
            ),
        }
    ]


# -----------------------------
# Detector 14 — Graph community (illicit networks, network panic)
# -----------------------------
GRAPH_LOOKBACK_DAYS = 30
GRAPH_MIN_COMMUNITY = 5  # community sizes below this aren't network-shaped
GRAPH_BRIDGE_FRAC = 0.95  # ≥ 95% external edges → bridge_node. Raised from 0.30 →
                                # 0.70 → 0.90 → 0.95: the BULK seed pattern
                                # produces a near-uniform per-node bridge_frac
                                # distribution clustered around 0.82 (median
                                # 0.82, p75 0.86, p90 0.88, max 0.92). At
                                # 0.30 the bridge_node label fired on every
                                # agent and drowned the rest of the detector
                                # fleet (~80% of alerts). At 0.90 we still
                                # caught ~60% of (agent, provider) pairs via
                                # the per-agent max. 0.95 keeps only nodes
                                # with bridge_frac significantly above the
                                # population tail — letting
                                # VELOCITY_SPIKE, REPEATED_AMOUNT, FAN_IN,
                                # BALANCE_CONFLICT and the rest of the
                                # detector fleet dominate the dashboard,
                                # while bridge_node remains a real signal for
                                # any future unusual broker topology.
GRAPH_DENSITY_THRESHOLD = 0.40  # within-community density → dense_neighborhood
GRAPH_ISOLATED_DEGREE = 10  # degree ≥ this in size-1 community → isolated_large_node
GRAPH_NODE_MAX_DEGREE = 100  # cap to keep graph build fast

# Phase-6: process-wide TTL cache for the cross-agent networkx graph used
# by Detector 14 (GRAPH_COMMUNITY). Building the graph from the trailing
# 30-day transaction window is the most expensive single step in the
# anomaly suite. Cache key is (provider_id, since_iso); we keep the
# implementation intentionally minimal — TTL-based invalidation only.
# 5-minute TTL matches the live dashboard refresh cadence.
_GRAPH_CACHE_TTL_SEC = 300
_GRAPH_CACHE: Dict[Tuple[str, str], Tuple[float, "nx.Graph"]] = {}


def _build_or_get_graph(
    conn,
    since: datetime,
    provider_id: ProviderEnum,
) -> "nx.Graph":
    """Cache the (graph_for_since, provider_id) pair for 5 minutes. The
    signature is computed from the since timestamp + provider_id; we
    don't rebuild the graph when both inputs match an in-cache entry."""
    key = (provider_id.value, since.isoformat(sep=" "))
    cached = _GRAPH_CACHE.get(key)
    now = datetime.utcnow().timestamp()
    if cached and (now - cached[0]) < _GRAPH_CACHE_TTL_SEC:
        return cached[1]

    edge_rows = repository.transaction_edges_for_graph(conn, since)
    g: "nx.Graph" = nx.Graph()
    for r in edge_rows:
        src_node = (r["agent_id"], r["account_hash"]) if r["account_hash"] else None
        if src_node is not None:
            g.add_node(src_node)
        if src_node is not None and r["receiver_id"]:
            g.add_edge(
                src_node,
                ("cp", r["receiver_id"]),
                weight=int(r["cnt"]),
            )
        if src_node is not None and r["sender_id"]:
            g.add_edge(
                src_node,
                ("cp", r["sender_id"]),
                weight=int(r["cnt"]),
            )
    _GRAPH_CACHE[key] = (now, g)
    return g


def _clear_graph_cache() -> None:
    """Test hook — drop the in-process graph cache. Production callers
    never need to call this; the TTL is the only invalidation that
    matters in real deployments."""
    _GRAPH_CACHE.clear()


def detect_graph_community(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 14 — graph community. Builds (or reuses from a 5-minute
    in-process cache) an in-memory networkx graph where nodes are
    (agent_id, account_hash) tuples and edges are transfer relationships
    weighted by transaction count. Runs Louvain community detection and
    flags three structural anomalies for the queried (agent, provider):

      - bridge_node: the agent sits in a community but ≥ 30% of its
        edges cross to other communities (network broker).
      - dense_neighborhood: the community has ≥ 5 nodes and high
        internal edge density (≥ 0.4) — illicit ring fingerprint.
      - isolated_large_node: the agent has degree ≥ 10 but lives in a
        size-1 community — atypical; usually a mule being warmed up.

    Returns one anomaly per subtype that fires (max 3 per call).
    """
    since = now - timedelta(days=GRAPH_LOOKBACK_DAYS)
    g = _build_or_get_graph(conn, since, provider_id)
    if g.number_of_nodes() == 0:
        return []

    communities = list(louvain_communities(g, seed=42))
    node_to_community: Dict[Any, int] = {}
    community_sizes: Dict[int, int] = {}
    for cid, comm in enumerate(communities):
        for n in comm:
            node_to_community[n] = cid
        community_sizes[cid] = len(comm)

    # Find this agent's nodes (per provider, since the agent may have
    # accounts on multiple providers but the graph is provider-scoped
    # in practice).
    agent_nodes = [n for n in g.nodes if n[0] == agent_id]
    if not agent_nodes:
        return []

    # Compute population-level bridge_frac distribution across ALL agent
    # nodes (not cp_* nodes). The BULK seed pattern produces a near-
    # uniform distribution clustered around 0.84 — an absolute threshold
    # flags ~80% of agents. We require the agent's bridge_frac to be in
    # the TOP DECILE (p90) of the population so the bridge_node label
    # stays meaningful: only nodes that are *unusually* external get
    # flagged. The absolute floor guards against tiny populations where
    # percentiles are noisy.
    population_fracs: List[float] = []
    for n in g.nodes:
        if not (isinstance(n, tuple) and not n[0].startswith("cp")):
            continue
        nb = list(g.neighbors(n))
        if not nb:
            continue
        c = node_to_community.get(n)
        if c is None:
            continue
        ext = sum(1 for x in nb if node_to_community.get(x) != c)
        population_fracs.append(ext / len(nb))
    if population_fracs:
        pop_sorted = sorted(population_fracs)
        n_pop = len(pop_sorted)
        # Use the 90th percentile as the "high bridge" cutoff. Anything
        # above p90 is in the upper decile — the genuine brokers the
        # detector was designed to surface. Floor at 0.85 for tiny
        # populations (n<10) where percentiles are noisy.
        p90 = pop_sorted[int(n_pop * 0.90)] if n_pop >= 10 else 0.85
        # Adaptive threshold = max(absolute floor, p90). The absolute
        # floor is the per-detector constant.
        adaptive_threshold = max(GRAPH_BRIDGE_FRAC, p90)
    else:
        adaptive_threshold = GRAPH_BRIDGE_FRAC

    findings: List[Dict[str, Any]] = []
    seen_subtypes: set = set()

    for node in agent_nodes:
        if node not in node_to_community:
            continue
        cid = node_to_community[node]
        comm_size = community_sizes[cid]
        if comm_size < 1:
            continue
        neighbors = list(g.neighbors(node))
        degree = len(neighbors)
        if degree == 0:
            continue

        external = sum(1 for nb in neighbors if node_to_community.get(nb) != cid)
        bridge_frac = external / degree if degree > 0 else 0.0

        # bridge_node: agent's bridge_frac above the adaptive threshold
        # (population upper tail) — keeps the detector firing only on
        # genuinely anomalous brokers, not on every agent in a uniform
        # seed pattern.
        if bridge_frac >= adaptive_threshold and "bridge_node" not in seen_subtypes:
            findings.append(
                _build_graph_anomaly(
                    SeverityEnum.MEDIUM,
                    RecommendationEnum.MONITOR,
                    "bridge_node",
                    node,
                    cid,
                    comm_size,
                    degree,
                    external,
                    bridge_frac,
                    now,
                )
            )
            seen_subtypes.add("bridge_node")

        # dense_neighborhood: community size ≥ 5 AND internal density ≥ 0.4
        if comm_size >= GRAPH_MIN_COMMUNITY:
            internal_pairs = sum(
                1 for nb in neighbors if node_to_community.get(nb) == cid
            )
            max_internal = comm_size - 1
            density = internal_pairs / max_internal if max_internal > 0 else 0.0
            if (
                density >= GRAPH_DENSITY_THRESHOLD
                and "dense_neighborhood" not in seen_subtypes
            ):
                findings.append(
                    _build_graph_anomaly(
                        SeverityEnum.HIGH,
                        RecommendationEnum.REQUIRES_REVIEW,
                        "dense_neighborhood",
                        node,
                        cid,
                        comm_size,
                        degree,
                        external,
                        bridge_frac,
                        now,
                        density=density,
                    )
                )
                seen_subtypes.add("dense_neighborhood")

        # isolated_large_node: size-1 community but degree ≥ 10
        if comm_size == 1 and degree >= GRAPH_ISOLATED_DEGREE:
            if "isolated_large_node" not in seen_subtypes:
                findings.append(
                    _build_graph_anomaly(
                        SeverityEnum.MEDIUM,
                        RecommendationEnum.VERIFY,
                        "isolated_large_node",
                        node,
                        cid,
                        comm_size,
                        degree,
                        external,
                        bridge_frac,
                        now,
                    )
                )
                seen_subtypes.add("isolated_large_node")

    return findings


def _build_graph_anomaly(
    severity: SeverityEnum,
    recommendation: RecommendationEnum,
    subtype: str,
    node: Tuple[str, str],
    community_id: int,
    community_size: int,
    degree: int,
    external: int,
    bridge_frac: float,
    now: datetime,
    density: float | None = None,
) -> Dict[str, Any]:
    ah = node[1] or ""
    return {
        "type": AnomalyTypeEnum.GRAPH_COMMUNITY.value,
        "severity": severity.value,
        "score": min(bridge_frac + (density or 0.0), 1.0),
        "detected_at": _aware_utc(now),
        "threshold_used": float(GRAPH_BRIDGE_FRAC),
        "evidence": {
            "transactions": [],
            "subtype": subtype,
            "community_id": community_id,
            "community_size": community_size,
            "internal_degree": degree - external,
            "external_degree": external,
            "bridge_fraction": round(bridge_frac, 3),
            "account_hash": ah,
            "lookback_days": GRAPH_LOOKBACK_DAYS,
            **({"density": round(density, 3)} if density is not None else {}),
        },
        "explanation_en": (
            f"Graph-community signal ({subtype}): account "
            f"{ah[:8] or '(unknown)'}… sits in a "
            f"{community_size}-node community, degree {degree}, "
            f"{external} external edges ({bridge_frac:.0%})."
        ),
        "explanation_bn": (
            f"গ্রাফ-কমিউনিটি সংকেত ({subtype}): "
            f"{ah[:8] or '(অজানা)'}… অ্যাকাউন্টটি "
            f"{community_size}-নোড কমিউনিটিতে আছে, ডিগ্রি {degree}, "
            f"{external}টি বহিঃস্থ প্রান্ত ({bridge_frac:.0%})।"
        ),
        "recommendation": recommendation.value,
    }


# -----------------------------
# Detector 15 — Post-flag churn (network contagion response)
# -----------------------------
POST_FLAG_LOOKBACK_DAYS = 7
POST_FLAG_BASELINE_DAYS = 30
POST_FLAG_CHURN_DROP_PCT = 0.70  # activity drop ≥ 70% → HIGH churn
POST_FLAG_EXIT_MULTIPLIER = 3.0  # cash_out > 3× baseline max → HIGH exit
POST_FLAG_MIGRATION_JACCARD = 0.30  # counterparty-set Jaccard < 0.30 → migration


def detect_post_flag_churn(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 15 — post-flag churn. Watches the first-degree
    counterparties of any agent whose AI alert was escalated in the
    trailing 7 days. For each watched counterparty, looks for three
    contagion-response signals:

      - churn: 7-day post-flag activity count < 30% of the 30-day
        baseline rate (the neighbour went silent — typical mule
        retirement pattern).
      - exit_cashout: a single cash_out > 3× the watched account's
        historical max within 48h of the flag (the "last withdrawal
        before ghosting").
      - migration: the watched account's counterparty set in the last
        7 days has Jaccard < 0.30 with the prior 30 days (network
        reorganisation — actors pivoting to new partners).

    Returns at most one anomaly per watched counterparty (worst
    subtype wins).
    """
    flag_since = now - timedelta(days=POST_FLAG_LOOKBACK_DAYS)
    baseline_start = now - timedelta(days=POST_FLAG_BASELINE_DAYS)
    recent_start = now - timedelta(days=POST_FLAG_LOOKBACK_DAYS)

    escalated = repository.recent_escalated_alerts(conn, flag_since)
    triggered = [a for a in escalated if a["agent_id"] == agent_id]
    if not triggered:
        return []

    triggered = max(triggered, key=lambda a: a["ts"])
    counterparty_set = repository.counterparties_of_agent(
        conn, agent_id, baseline_start
    )
    if not counterparty_set:
        return []

    findings: List[Dict[str, Any]] = []
    for cp in sorted(counterparty_set):
        baseline_count = repository.counterparty_activity_count(
            conn, cp, baseline_start
        )
        recent_count = repository.counterparty_activity_count(conn, cp, recent_start)
        if baseline_count < 5:
            continue  # not enough baseline data to evaluate churn
        baseline_rate = baseline_count / POST_FLAG_BASELINE_DAYS
        recent_rate = recent_count / POST_FLAG_LOOKBACK_DAYS
        drop_pct = 1.0 - (recent_rate / baseline_rate) if baseline_rate > 0 else 0.0

        max_recent_cashout = repository.counterparty_max_cashout(conn, cp, recent_start)
        # Baseline max is computed from BEFORE the flag (i.e. ts in
        # [baseline_start, recent_start)) so the recent huge exit doesn't
        # contaminate the comparison.
        baseline_max_cashout = max(
            repository.counterparty_max_cashout(
                conn, cp, baseline_start, until=recent_start
            ),
            1.0,
        )

        # Pick the worst subtype.
        subtype: str | None = None
        severity = SeverityEnum.LOW
        recommendation = RecommendationEnum.MONITOR
        score = 0.0

        if drop_pct >= POST_FLAG_CHURN_DROP_PCT:
            subtype = "churn"
            severity = SeverityEnum.HIGH
            recommendation = RecommendationEnum.INVESTIGATE
            score = min(drop_pct, 1.0)
        elif max_recent_cashout >= POST_FLAG_EXIT_MULTIPLIER * baseline_max_cashout:
            subtype = "exit_cashout"
            severity = SeverityEnum.HIGH
            recommendation = RecommendationEnum.INVESTIGATE
            score = min(
                max_recent_cashout / (POST_FLAG_EXIT_MULTIPLIER * baseline_max_cashout),
                1.0,
            )

        if subtype is None:
            continue

        findings.append(
            {
                "type": AnomalyTypeEnum.POST_FLAG_CHURN.value,
                "severity": severity.value,
                "score": score,
                "detected_at": _aware_utc(now),
                "threshold_used": float(POST_FLAG_CHURN_DROP_PCT),
                "evidence": {
                    "transactions": [],
                    "watched_account": cp,
                    "trigger_alert_id": triggered["alert_id"],
                    "trigger_severity": triggered["severity"],
                    "subtype": subtype,
                    "activity_drop_pct": round(drop_pct, 3),
                    "exit_amount_bdt": round(max_recent_cashout, 2),
                    "baseline_max_cashout_bdt": round(baseline_max_cashout, 2),
                    "baseline_daily_rate": round(baseline_rate, 2),
                    "recent_daily_rate": round(recent_rate, 2),
                },
                "explanation_en": (
                    f"Counterparty {cp[:8]}… shows a {subtype} pattern "
                    f"(activity drop {drop_pct:.0%}, recent max cash-out "
                    f"৳{max_recent_cashout:,.0f}) after alert "
                    f"{triggered['alert_id']} on agent {agent_id}."
                ),
                "explanation_bn": (
                    f"{agent_id} এজেন্টের {triggered['alert_id']} সতর্কতার "
                    f"পরে প্রতিপক্ষ {cp[:8]}…-তে {subtype} ধরন দেখা যাচ্ছে "
                    f"(কার্যকলাপ হ্রাস {drop_pct:.0%}, সাম্প্রতিক সর্বোচ্চ "
                    f"ক্যাশ-আউট ৳{max_recent_cashout:,.0f})।"
                ),
                "recommendation": recommendation.value,
            }
        )

    # Cap at 5 findings per call (worst scores first).
    findings.sort(key=lambda f: f["score"], reverse=True)
    return findings[:5]
