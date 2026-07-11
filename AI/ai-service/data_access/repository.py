"""Read-only repository functions.

RULE: every function takes provider_id and includes it in WHERE.
RULE: never write to the DB. Never run UPDATE/INSERT/DELETE.
RULE: never accept provider_id as a list — one query function call = one
       provider scope. The router orchestrates multi-provider calls.

The provider-boundary test (tests/test_provider_boundary.py) enforces
the first rule automatically by passing known-bad provider_ids and
asserting no rows come back.
"""

from datetime import datetime
from typing import Dict, List, Optional

from models.enums import ProviderEnum


# -----------------------------
# Transactions
# -----------------------------


def recent_transactions(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
    limit: int = 5000,
) -> List[Dict]:
    """All transactions for (agent, provider) since `since`.

    Used by forecaster window slicing, detectors A/B/D/E.

    Phase 4: also returns the new optional columns (sender_id,
    receiver_id, zone_id, customer_id) so detectors 4/6/8/10 can read
    them when present.
    """
    cur = conn.execute(
        """
        SELECT tx_id, agent_id, provider_id, ts, type, amount, account_hash,
               status, sender_id, receiver_id, zone_id, customer_id
        FROM transactions
        WHERE agent_id = ? AND provider_id = ? AND ts >= ?
        ORDER BY ts ASC
        LIMIT ?
        """,
        (agent_id, provider_id.value, since, limit),
    )
    return [dict(row) for row in cur.fetchall()]


def transactions_in_hour_bucket(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    hour_of_day: int,
    lookback_days: int = 7,
    exclude_since: Optional[datetime] = None,
) -> List[Dict]:
    """Used by Detector A and E baselines (same hour-of-day, trailing N days).

    `exclude_since`: if set, exclude rows with `ts >= exclude_since`. Detector E
    uses this to drop the current-window rows from its baseline so a spike
    doesn't inflate the baseline it is being compared against.
    """
    where_extra = ""
    params: List = [agent_id, provider_id.value, f"-{lookback_days} days", hour_of_day]
    if exclude_since is not None:
        where_extra = "  AND ts < ?"
        params.append(exclude_since)
    cur = conn.execute(
        f"""
        SELECT tx_id, ts, amount, status
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= datetime('now', ?)
          AND CAST(strftime('%H', ts) AS INTEGER) = ?
          {where_extra}
        """,
        params,
    )
    return [dict(row) for row in cur.fetchall()]


# -----------------------------
# Balances
# -----------------------------


def current_balance(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
) -> Optional[float]:
    """Latest reported balance. None if no rows."""
    cur = conn.execute(
        """
        SELECT current_balance
        FROM balances
        WHERE agent_id = ? AND provider_id = ?
        ORDER BY ts DESC
        LIMIT 1
        """,
        (agent_id, provider_id.value),
    )
    row = cur.fetchone()
    return None if row is None else float(row["current_balance"])


def balance_at(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    at: datetime,
) -> Optional[float]:
    """Used by Detector C balance conflict (opening balance)."""
    cur = conn.execute(
        """
        SELECT current_balance
        FROM balances
        WHERE agent_id = ? AND provider_id = ? AND ts <= ?
        ORDER BY ts DESC
        LIMIT 1
        """,
        (agent_id, provider_id.value, at),
    )
    row = cur.fetchone()
    return None if row is None else float(row["current_balance"])


# -----------------------------
# Provider feed freshness (chunk 11 consumer)
# -----------------------------


def feed_last_update(
    conn,
    provider_id: ProviderEnum,
) -> Optional[datetime]:
    cur = conn.execute(
        """
        SELECT MAX(ts) AS last_ts
        FROM provider_feeds
        WHERE provider_id = ?
        """,
        (provider_id.value,),
    )
    row = cur.fetchone()
    return None if row is None or row["last_ts"] is None else row["last_ts"]


def feed_intervals(
    conn,
    provider_id: ProviderEnum,
    lookback_days: int = 7,
) -> List[float]:
    """Time deltas in minutes between consecutive feed updates.

    Used to compute the per-provider `typical_interval_minutes` for
    adaptive freshness thresholds (refined plan §5.1).
    """
    cur = conn.execute(
        """
        SELECT ts FROM provider_feeds
        WHERE provider_id = ? AND ts >= datetime('now', ?)
        ORDER BY ts ASC
        """,
        (provider_id.value, f"-{lookback_days} days"),
    )
    timestamps = [datetime.fromisoformat(r["ts"]) for r in cur.fetchall()]
    if len(timestamps) < 2:
        return []
    return [
        (timestamps[i] - timestamps[i - 1]).total_seconds() / 60.0
        for i in range(1, len(timestamps))
    ]


# -----------------------------
# Multi-provider queries (intentionally NOT one of: bulk_by_providers)
# -----------------------------


def all_providers_feed_freshness(conn) -> Dict[ProviderEnum, Dict]:
    """The ONE function that legitimately reads across providers.

    It still scopes by provider_id internally — it just loops over the
    four known providers and calls feed_last_update / feed_intervals for
    each. Used only by /data-quality/feed-freshness.
    """
    out: Dict[ProviderEnum, Dict] = {}
    for pid in ProviderEnum:
        out[pid] = {
            "last_update_ts": feed_last_update(conn, pid),
            "intervals": feed_intervals(conn, pid),
        }
    return out


def load_hourly_drain_history(
    conn,
    agent_id: str,
    provider_id: str,
    hours: int = 720,
) -> List[Dict]:
    """Hourly cash-out drain for (agent, provider).

    Returns list of dicts with 'ds' (ISO hour string) and 'y' (float sum),
    oldest first. Used for hourly-level analysis.
    """
    cur = conn.execute(
        """
        SELECT
            strftime('%Y-%m-%dT%H:00:00', ts) AS ds,
            COALESCE(SUM(amount), 0.0) AS y
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND type = 'cash_out'
          AND status = 'success'
        GROUP BY ds
        ORDER BY ds DESC
        LIMIT ?
        """,
        (agent_id, provider_id, hours),
    )
    rows = [dict(row) for row in cur.fetchall()]
    rows.reverse()  # oldest first
    return rows


def load_daily_drain_history(
    conn,
    agent_id: str,
    provider_id: str,
    days: int = 365,
) -> List[Dict]:
    """Daily cash-out drain for (agent, provider).

    Returns list of dicts with 'ds' (ISO date string) and 'y' (float sum),
    oldest first. Used by the forecaster for daily-level EWMA.
    """
    cur = conn.execute(
        """
        SELECT
            strftime('%Y-%m-%d', ts) AS ds,
            COALESCE(SUM(amount), 0.0) AS y
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND type = 'cash_out'
          AND status = 'success'
        GROUP BY ds
        ORDER BY ds ASC
        LIMIT ?
        """,
        (agent_id, provider_id, days),
    )
    return [dict(row) for row in cur.fetchall()]


# -----------------------------
# Phase 4 helpers — detectors 4 (circular), 6 (time/geo),
# 8 (fan-in), 9 (ratio), 10 (cross-provider)
# -----------------------------


def transactions_by_sender_receiver(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> List[Dict]:
    """Used by Pattern 4 (circular activity).

    Returns one row per (sender_id, receiver_id) pair within the window:
    ``{sender_id, receiver_id, count, total_amount}``.
    Rows where sender_id or receiver_id is NULL are excluded.
    """
    cur = conn.execute(
        """
        SELECT sender_id,
               receiver_id,
               COUNT(*) AS cnt,
               COALESCE(SUM(amount), 0.0) AS total
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= ?
          AND sender_id IS NOT NULL
          AND receiver_id IS NOT NULL
        GROUP BY sender_id, receiver_id
        ORDER BY cnt DESC
        """,
        (agent_id, provider_id.value, since),
    )
    return [dict(r) for r in cur.fetchall()]


def hourly_activity_distribution(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    days: int = 14,
) -> Dict[int, int]:
    """Used by Pattern 6a (odd-hour activity).

    Returns a dict ``{hour_of_day: count}`` of historical transaction
    counts over the trailing N days, used to compute per-agent normal
    hours. Hours with zero history are absent from the dict.
    """
    cur = conn.execute(
        """
        SELECT CAST(strftime('%H', ts) AS INTEGER) AS hour, COUNT(*) AS cnt
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= datetime('now', ?)
        GROUP BY hour
        """,
        (agent_id, provider_id.value, f"-{days} days"),
    )
    return {int(r["hour"]): int(r["cnt"]) for r in cur.fetchall()}


def transactions_with_zone_for_account(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    account_hash: str,
    since: datetime,
) -> List[Dict]:
    """Used by Pattern 6b (implausible travel).

    Returns transactions for this account carrying a non-null zone_id,
    ordered by ts ascending.
    """
    cur = conn.execute(
        """
        SELECT tx_id, ts, zone_id
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND account_hash = ?
          AND ts >= ?
          AND zone_id IS NOT NULL
        ORDER BY ts ASC
        """,
        (agent_id, provider_id.value, account_hash, since),
    )
    return [dict(r) for r in cur.fetchall()]


def fan_in_for_receiver(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> Dict:
    """Used by Pattern 8 (fan-in).

    Returns ``{distinct_senders, total_amount, tx_count}`` for this
    (agent, provider) over the window — counting cash-in transactions
    (where the agent is the receiver).
    """
    cur = conn.execute(
        """
        SELECT COUNT(DISTINCT sender_id) AS distinct_senders,
               COUNT(*) AS tx_count,
               COALESCE(SUM(amount), 0.0) AS total
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND type = 'cash_in'
          AND ts >= ?
          AND sender_id IS NOT NULL
        """,
        (agent_id, provider_id.value, since),
    )
    row = cur.fetchone()
    return {
        "distinct_senders": int(row["distinct_senders"]) if row else 0,
        "tx_count": int(row["tx_count"]) if row else 0,
        "total_amount": float(row["total"]) if row else 0.0,
    }


def daily_totals_by_type(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    days: int = 30,
) -> List[Dict]:
    """Used by Pattern 9 (ratio drift).

    Returns ``[{date, cash_in, cash_out}, ...]`` oldest first over the
    trailing N days.
    """
    cur = conn.execute(
        """
        SELECT strftime('%Y-%m-%d', ts) AS d,
               COALESCE(SUM(CASE WHEN type = 'cash_in'  THEN amount ELSE 0 END), 0.0) AS cash_in,
               COALESCE(SUM(CASE WHEN type = 'cash_out' THEN amount ELSE 0 END), 0.0) AS cash_out
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= datetime('now', ?)
          AND status = 'success'
        GROUP BY d
        ORDER BY d ASC
        """,
        (agent_id, provider_id.value, f"-{days} days"),
    )
    return [dict(r) for r in cur.fetchall()]


def cross_provider_customer_cooccurrences(
    conn,
    since: datetime,
    window_minutes: int = 30,
) -> List[Dict]:
    """Used by Pattern 10 (cross-provider timing).

    Note: this is the ONE query in the codebase that legitimately reads
    across providers (similar to ``all_providers_feed_freshness``).
    Scans for ``customer_id`` rows that appear under ≥2 providers within
    ``window_minutes`` of each other at the same ``zone_id``.

    Returns ``[{customer_id, providers, cooccurrences, last_zone}, ...]``.
    """
    cur = conn.execute(
        """
        SELECT customer_id, provider_id, ts, zone_id
        FROM transactions
        WHERE customer_id IS NOT NULL
          AND ts >= ?
        ORDER BY customer_id, ts ASC
        """,
        (since,),
    )
    rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        return []
    by_customer: Dict[str, List[Dict]] = {}
    for r in rows:
        by_customer.setdefault(r["customer_id"], []).append(r)

    cooccurrences: List[Dict] = []
    win_sec = window_minutes * 60
    for cid, events in by_customer.items():
        if len(events) < 2:
            continue
        seen_provider_pairs = set()
        count = 0
        last_zone = None
        for i in range(len(events)):
            for j in range(i + 1, len(events)):
                a, b = events[i], events[j]
                if a["provider_id"] == b["provider_id"]:
                    continue
                try:
                    ta = datetime.fromisoformat(a["ts"])
                    tb = datetime.fromisoformat(b["ts"])
                except (TypeError, ValueError):
                    continue
                if abs((tb - ta).total_seconds()) <= win_sec:
                    if (
                        a.get("zone_id")
                        and b.get("zone_id")
                        and a["zone_id"] == b["zone_id"]
                    ):
                        pair = tuple(sorted([a["provider_id"], b["provider_id"]]))
                        seen_provider_pairs.add(pair)
                        count += 1
                        last_zone = a["zone_id"]
        if seen_provider_pairs:
            cooccurrences.append(
                {
                    "customer_id": cid,
                    "providers": sorted(seen_provider_pairs),
                    "cooccurrences": count,
                    "last_zone": last_zone,
                }
            )
    return cooccurrences
