"""redacted"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean, stdev
from typing import Any, Dict, List, Optional, Tuple

from data_access import repository
from data_access.zones import MAX_SPEED_KMH, distance_km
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
REPEATED_BUCKET_NEAREST = 100  # nearest 100 BDT

CONFLICT_THRESHOLD_DEFAULT = 0.05  # 5%
CONFLICT_WINDOW_HOURS = 24
CONFLICT_BASELINE_MIN = 100.0  # floor opening balance to avoid div by ~0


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
) -> List[Dict[str, Any]]:
    baseline = _velocity_baseline(conn, agent_id, provider_id, now.hour, now=now)
    threshold = adaptive_threshold(
        [float(z) for z in baseline],
        default=Z_THRESHOLD_DEFAULT,
    )
    if len(baseline) < 30:
        # not enough baseline — flat threshold
        threshold = Z_THRESHOLD_DEFAULT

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
) -> List[Dict[str, Any]]:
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

    # Adaptive MIN_COUNT
    history_counts = [len(v) for v in buckets.values()] or [0]
    min_count = adaptive_count_threshold(
        history_counts,
        default=MIN_REPEATED_COUNT_DEFAULT,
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
# Detector D — Structuring / splitting (refined plan §4.4)
# -----------------------------
STRUCTURING_WINDOW_MIN = 15
MIN_STRUCTURING_COUNT = 4
STRUCTURING_ATTENTION_THRESHOLD = 25_000.0  # BDT
STRUCTURING_HIGH_TOTAL_MULTIPLIER = 2.0  # >= 2x threshold => HIGH severity


def detect_structuring(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """redacted"unusual"), not
    "requires_review". The distinction is documented in
    RESPONSIBLE_DESIGN.md.
    """
    txs = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=STRUCTURING_WINDOW_MIN),
    )
    relevant = [t for t in txs if t["type"] in ("cash_out", "send")]
    if not relevant:
        return []

    by_account: Dict[str, List[Dict]] = defaultdict(list)
    for t in relevant:
        by_account[t["account_hash"]].append(t)

    anomalies = []
    for account_hash, group in by_account.items():
        if len(group) < MIN_STRUCTURING_COUNT:
            continue
        total = sum(t["amount"] for t in group)
        avg_amount = total / len(group)

        if avg_amount >= STRUCTURING_ATTENTION_THRESHOLD:
            continue
        if total < STRUCTURING_ATTENTION_THRESHOLD:
            continue

        severity = (
            SeverityEnum.HIGH
            if total
            >= STRUCTURING_HIGH_TOTAL_MULTIPLIER * STRUCTURING_ATTENTION_THRESHOLD
            else SeverityEnum.MEDIUM
        )
        score = min(
            total
            / (STRUCTURING_HIGH_TOTAL_MULTIPLIER * STRUCTURING_ATTENTION_THRESHOLD),
            1.0,
        )

        anomalies.append(
            {
                "type": AnomalyTypeEnum.STRUCTURING_PATTERN.value,
                "severity": severity.value,
                "score": score,
                "detected_at": _aware_utc(now),
                "threshold_used": float(STRUCTURING_ATTENTION_THRESHOLD),
                "evidence": {
                    "transactions": [_tx_ref(t) for t in group],
                    "account_hash": account_hash,
                    "count": len(group),
                    "total_amount": total,
                    "avg_amount": avg_amount,
                    "attention_threshold_bdt": STRUCTURING_ATTENTION_THRESHOLD,
                    "window_minutes": STRUCTURING_WINDOW_MIN,
                },
                "explanation_en": (
                    f"{len(group)} small transactions totaling "
                    f"{total:,.0f} BDT from one account in "
                    f"{STRUCTURING_WINDOW_MIN} minutes."
                ),
                "explanation_bn": (
                    f"একই অ্যাকাউন্ট থেকে {STRUCTURING_WINDOW_MIN} মিনিটে "
                    f"{len(group)}টি ছোট লেনদেনে মোট {total:,.0f} টাকা।"
                ),
                # Deliberately the softest tier — see RESPONSIBLE_DESIGN.md
                "recommendation": RecommendationEnum.UNUSUAL.value,
            }
        )
    return anomalies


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
        exclude_since=now - timedelta(minutes=FAILURE_WINDOW_MIN),
    )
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
# Detector 6a — Odd-hour activity (off-normal hour of day)
# -----------------------------
ODD_HOUR_WINDOW_MIN = 60
ODD_HOUR_MIN_HISTORY_DAYS = 14
ODD_HOUR_MIN_HISTORY_HOURS = 7
ODD_HOUR_FALLBACK_BUSINESS_HOURS = set(range(8, 22))  # 8 AM–10 PM


def detect_odd_hour(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 6a — odd-hour activity. Looks for transactions in the
    trailing ``ODD_HOUR_WINDOW_MIN`` minutes whose hour-of-day has zero
    historical activity for this (agent, provider).

    If fewer than ``ODD_HOUR_MIN_HISTORY_DAYS`` of history exists, falls
    back to global business hours (8 AM–10 PM).
    """
    history = repository.hourly_activity_distribution(
        conn,
        agent_id,
        provider_id,
        days=ODD_HOUR_MIN_HISTORY_DAYS,
    )

    recent = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=ODD_HOUR_WINDOW_MIN),
    )
    if not recent:
        return []

    odd_hours: set = set()
    # History is "present" when at least one hour has any count. The
    # total hours with counts must still be ≥ MIN_HISTORY_HOURS to make
    # the per-agent baseline meaningful (otherwise fall back to global
    # business hours).
    history_present = len(history) >= ODD_HOUR_MIN_HISTORY_HOURS
    for t in recent:
        ts = t["ts"]
        if not isinstance(ts, str):
            continue
        try:
            dt = datetime.fromisoformat(ts)
        except ValueError:
            continue
        h = dt.hour
        if history_present:
            if history.get(h, 0) == 0:
                odd_hours.add(h)
        else:
            if h not in ODD_HOUR_FALLBACK_BUSINESS_HOURS:
                odd_hours.add(h)

    if not odd_hours:
        return []

    flagged = [t for t in recent if _hour_of(t) in odd_hours]
    score = min(len(flagged) / 5.0, 1.0)
    severity = SeverityEnum.HIGH if len(flagged) >= 5 else SeverityEnum.MEDIUM

    return [
        {
            "type": AnomalyTypeEnum.ODD_HOUR_ACTIVITY.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(0),
            "evidence": {
                "transactions": [_tx_ref(t) for t in flagged],
                "odd_hours": sorted(odd_hours),
                "count": len(flagged),
                "history_days_used": (
                    ODD_HOUR_MIN_HISTORY_DAYS if len(history) >= 7 else 0
                ),
                "window_minutes": ODD_HOUR_WINDOW_MIN,
            },
            "explanation_en": (
                f"{len(flagged)} transactions outside this agent's "
                f"normal hours in the last "
                f"{ODD_HOUR_WINDOW_MIN} minutes."
            ),
            "explanation_bn": (
                f"গত {ODD_HOUR_WINDOW_MIN} মিনিটে এই এজেন্টের স্বাভাবিক "
                f"সময়ের বাইরে {len(flagged)}টি লেনদেন।"
            ),
            "recommendation": RecommendationEnum.MONITOR.value,
        }
    ]


def _hour_of(t: Dict) -> int | None:
    ts = t.get("ts")
    if not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts).hour
    except ValueError:
        return None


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


# -----------------------------
# Detector 10 — Cross-provider timing
# -----------------------------
CROSS_PROVIDER_WINDOW_MIN = 30
CROSS_PROVIDER_MIN_COOCCURRENCES = 2
CROSS_PROVIDER_LOOKBACK_DAYS = 7


def detect_cross_provider_timing(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> List[Dict[str, Any]]:
    """Pattern 10 — cross-provider timing. Flags when a single
    ``customer_id`` appears cashing-out under ≥2 providers within
    ``CROSS_PROVIDER_WINDOW_MIN`` at the same ``zone_id``.

    The helper query reads across providers deliberately — this is the
    ONE detector that does so. The agent_id scope is enforced at the
    *customer* level: rows not associated with this agent's provider
    feed are still scanned (because the customer may have been seen
    elsewhere).

    Returns at most one anomaly — the worst customer by cooccurrences.
    """
    rows = repository.cross_provider_customer_cooccurrences(
        conn,
        now - timedelta(days=CROSS_PROVIDER_LOOKBACK_DAYS),
        window_minutes=CROSS_PROVIDER_WINDOW_MIN,
    )
    flagged = [
        r for r in rows if r["cooccurrences"] >= CROSS_PROVIDER_MIN_COOCCURRENCES
    ]
    if not flagged:
        return []

    worst = max(flagged, key=lambda r: r["cooccurrences"])
    # worst["providers"] is a list of pairs (tuples); flatten to a
    # unique sorted list of provider ids for the narrative.
    flat_providers = sorted({p for pair in worst["providers"] for p in pair})
    severity = (
        SeverityEnum.HIGH
        if worst["cooccurrences"] >= 2 * CROSS_PROVIDER_MIN_COOCCURRENCES
        else SeverityEnum.MEDIUM
    )
    score = min(worst["cooccurrences"] / 10.0, 1.0)

    return [
        {
            "type": AnomalyTypeEnum.CROSS_PROVIDER_TIMING.value,
            "severity": severity.value,
            "score": score,
            "detected_at": _aware_utc(now),
            "threshold_used": float(CROSS_PROVIDER_MIN_COOCCURRENCES),
            "evidence": {
                "customer_id": worst["customer_id"],
                "providers": flat_providers,
                "cooccurrences": worst["cooccurrences"],
                "last_zone": worst["last_zone"],
                "window_minutes": CROSS_PROVIDER_WINDOW_MIN,
                "lookback_days": CROSS_PROVIDER_LOOKBACK_DAYS,
            },
            "explanation_en": (
                f"Customer {worst['customer_id']} appeared on "
                f"{', '.join(flat_providers)} at "
                f"{worst['cooccurrences']} co-occurrences within "
                f"{CROSS_PROVIDER_WINDOW_MIN} minutes (zone "
                f"{worst['last_zone']})."
            ),
            "explanation_bn": (
                f"গ্রাহক {worst['customer_id']} {CROSS_PROVIDER_WINDOW_MIN} "
                f"মিনিটের মধ্যে {', '.join(flat_providers)}-এ "
                f"{worst['cooccurrences']} বার একসাথে দেখা গেছে "
                f"(এলাকা {worst['last_zone']})।"
            ),
            "recommendation": RecommendationEnum.INVESTIGATE.value,
        }
    ]
