"""redacted"""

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
