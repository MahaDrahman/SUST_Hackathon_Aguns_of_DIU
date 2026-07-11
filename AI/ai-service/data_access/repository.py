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
    """
    cur = conn.execute(
        """
        SELECT tx_id, agent_id, provider_id, ts, type, amount, account_hash,
               status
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
