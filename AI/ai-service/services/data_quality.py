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

from datetime import datetime
from statistics import median
from typing import Dict, Optional

from data_access import repository
from models.enums import ConfidenceEnum, FeedStatusEnum, ProviderEnum


STALE_THRESHOLD_MIN_FLOOR = 5.0  # min stale threshold regardless of cadence
FEED_LOOKBACK_DAYS = 7
UNKNOWN_PROVIDER_CONFIDENCE_CAP = ConfidenceEnum.UNKNOWN
STALE_CONFIDENCE_CAP = ConfidenceEnum.LOW


def _coerce_provider(provider_id) -> ProviderEnum:
    """Accept either the enum or its string value."""
    if isinstance(provider_id, ProviderEnum):
        return provider_id
    return ProviderEnum(provider_id)


def _adaptive_stale_threshold(provider_id, conn) -> float:
    """3 × the provider's median inter-update interval, floored at
    STALE_THRESHOLD_MIN_FLOOR."""
    pid = _coerce_provider(provider_id)
    intervals = repository.feed_intervals(conn, pid, FEED_LOOKBACK_DAYS)
    if not intervals:
        return STALE_THRESHOLD_MIN_FLOOR
    typical = median(intervals)
    return max(3.0 * typical, STALE_THRESHOLD_MIN_FLOOR)


def compute_provider_feed_status(
    provider_id,
    conn,
    now: Optional[datetime] = None,
) -> Dict:
    """Returns a dict matching ProviderFeedStatus (chunk 02)."""
    pid = _coerce_provider(provider_id)
    now = now or datetime.utcnow()
    last_ts = repository.feed_last_update(conn, pid)
    intervals = repository.feed_intervals(conn, pid, FEED_LOOKBACK_DAYS)
    typical = median(intervals) if intervals else None
    stale_threshold = _adaptive_stale_threshold(pid, conn)

    if last_ts is None:
        status = FeedStatusEnum.UNKNOWN
        age_minutes = None
    else:
        # feed_last_update returns the raw sqlite-stored string; coerce
        # to datetime for arithmetic.
        if isinstance(last_ts, str):
            last_dt = datetime.fromisoformat(last_ts)
        else:
            last_dt = last_ts
        age_minutes = (now - last_dt).total_seconds() / 60.0
        status = (
            FeedStatusEnum.STALE
            if age_minutes > stale_threshold
            else FeedStatusEnum.FRESH
        )

    return {
        "provider_id": pid,
        "last_update_ts": last_ts,
        "age_minutes": age_minutes,
        "typical_interval_minutes": typical,
        "stale_threshold_minutes": stale_threshold,
        "status": status.value,
    }


def all_provider_feed_statuses(
    conn,
    now: Optional[datetime] = None,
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
    conn,
    limit: int = 50,
) -> list:
    """Read the alerts table for entries of type BALANCE_CONFLICT.

    This is the source for /data-quality/conflicts. The alerts table is
    written by Node.js — we just read it.

    The DB may not have the extended balance-conflict columns
    (`expected_balance`, `reported_balance`, `diff_pct`) — fall back to
    plain columns if those are absent.
    """
    try:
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
    except Exception:
        # Schema may not have the extended columns yet; degrade.
        try:
            cur = conn.execute(
                """
                SELECT alert_id, agent_id, provider_id, severity, ts
                FROM alerts
                WHERE type = 'BALANCE_CONFLICT'
                ORDER BY ts DESC
                LIMIT ?
                """,
                (limit,),
            )
            return [dict(row) for row in cur.fetchall()]
        except Exception:
            return []
