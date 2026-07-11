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
from typing import Dict, List, Optional, Tuple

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


# -----------------------------
# Detector 11 — Counterparty concentration
# -----------------------------


def outgoing_amounts_by_account(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> Dict[str, List[float]]:
    """Per-account outgoing transaction amounts in the trailing window.

    Used by Detector 11 to compute the per-agent Gini coefficient of
    outgoing amounts. Returns ``{account_hash: [amount, amount, ...]}``.
    """
    cur = conn.execute(
        """
        SELECT account_hash, amount
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND type = 'cash_out'
          AND status = 'success'
          AND ts >= ?
        ORDER BY account_hash, ts ASC
        """,
        (agent_id, provider_id.value, since),
    )
    out: Dict[str, List[float]] = {}
    for r in cur.fetchall():
        out.setdefault(r["account_hash"], []).append(float(r["amount"]))
    return out


def cash_in_out_by_counterparty(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> Dict[str, Dict[str, float]]:
    """Per-counterparty (cash_in_volume, cash_out_volume) totals.

    Used by Detector 11 to compute reciprocity ratios. Counterparty is
    proxied by ``account_hash`` for cash_out rows and by ``sender_id``
    for cash_in rows; we union them under a single key.

    Returns ``{counterparty: {'cash_in': float, 'cash_out': float}}``.
    """
    cur = conn.execute(
        """
        SELECT account_hash, sender_id, type, amount
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND status = 'success'
          AND ts >= ?
        """,
        (agent_id, provider_id.value, since),
    )
    out: Dict[str, Dict[str, float]] = {}
    for r in cur.fetchall():
        if r["type"] == "cash_out" and r["account_hash"]:
            cp = r["account_hash"]
            out.setdefault(cp, {"cash_in": 0.0, "cash_out": 0.0})["cash_out"] += float(
                r["amount"]
            )
        elif r["type"] == "cash_in" and r["sender_id"]:
            cp = r["sender_id"]
            out.setdefault(cp, {"cash_in": 0.0, "cash_out": 0.0})["cash_in"] += float(
                r["amount"]
            )
    return out


def transactions_for_respend(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> List[Dict]:
    """Returns all (cash_in, cash_out) rows in the window, time-ordered,
    so the detector can compute time-to-respend for each cash_in → next
    cash_out pair on the same account.
    """
    cur = conn.execute(
        """
        SELECT tx_id, account_hash, sender_id, type, amount, ts
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND status = 'success'
          AND ts >= ?
        ORDER BY account_hash, ts ASC
        """,
        (agent_id, provider_id.value, since),
    )
    return [dict(r) for r in cur.fetchall()]


# -----------------------------
# Detector 12 — Behavioral distance
# -----------------------------


def behavioral_baseline(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    as_of_date: str,
) -> Optional[Dict]:
    """Pull the cached feature vector for (agent, provider, as_of_date)
    from the ``behavioral_features`` cache. Returns None when no cached
    entry exists — caller falls back to population stats.
    """
    cur = conn.execute(
        """
        SELECT mean_amount, std_amount, mean_hour, std_hour,
               weekday_mix, counterparty_concentration, sample_size, computed_at
        FROM behavioral_features
        WHERE agent_id = ? AND provider_id = ? AND as_of_date = ?
        """,
        (agent_id, provider_id.value, as_of_date),
    )
    row = cur.fetchone()
    return None if row is None else dict(row)


def upsert_behavioral_baseline(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    as_of_date: str,
    mean_amount: float,
    std_amount: float,
    mean_hour: float,
    std_hour: float,
    weekday_mix_json: str,
    counterparty_concentration: float,
    sample_size: int,
    computed_at: str,
) -> None:
    """Idempotent insert-or-replace into the behavioural cache.
    Callers should wrap in a transaction if computing multiple entities.
    """
    conn.execute(
        """
        INSERT OR REPLACE INTO behavioral_features
            (agent_id, provider_id, as_of_date, mean_amount, std_amount,
             mean_hour, std_hour, weekday_mix, counterparty_concentration,
             sample_size, computed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            agent_id,
            provider_id.value,
            as_of_date,
            mean_amount,
            std_amount,
            mean_hour,
            std_hour,
            weekday_mix_json,
            counterparty_concentration,
            sample_size,
            computed_at,
        ),
    )


def population_feature_stats(
    conn,
    provider_id: ProviderEnum,
) -> Dict[str, float]:
    """Cross-agent population statistics used as the cold-start baseline
    when an entity has fewer than 30 days of history. Returns a dict
    with mean/std for amount and hour-of-day.
    """
    cur = conn.execute(
        """
        SELECT
            COALESCE(AVG(amount), 0.0)            AS mean_amount,
            COALESCE(AVG(amount * amount)
                     - AVG(amount) * AVG(amount), 0.0) AS var_amount,
            COALESCE(AVG(CAST(strftime('%H', ts) AS INTEGER)
                         + CAST(strftime('%M', ts) AS INTEGER) / 60.0), 0.0)
                                                 AS mean_hour
        FROM transactions
        WHERE provider_id = ?
          AND status = 'success'
          AND ts >= datetime('now', '-30 days')
        """,
        (provider_id.value,),
    )
    row = cur.fetchone()
    if row is None:
        return {
            "mean_amount": 0.0,
            "std_amount": 1.0,
            "mean_hour": 12.0,
            "std_hour": 6.0,
        }
    var = float(row["var_amount"] or 0.0)
    return {
        "mean_amount": float(row["mean_amount"] or 0.0),
        "std_amount": (var ** 0.5) or 1.0,
        "mean_hour": float(row["mean_hour"] or 12.0),
        "std_hour": 6.0,  # population hour-of-day doesn't have a meaningful variance from one query
    }


# -----------------------------
# Detector 13 — Multi-account linkage
# -----------------------------


def distinct_accounts_for_agent(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> List[str]:
    """Distinct account_hash values seen for this (agent, provider) in
    the trailing window. Used to enumerate the candidate pairs for
    Detector 13.
    """
    cur = conn.execute(
        """
        SELECT DISTINCT account_hash
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= ?
          AND account_hash IS NOT NULL
        """,
        (agent_id, provider_id.value, since),
    )
    return [r["account_hash"] for r in cur.fetchall()]


def counterparties_by_account(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> Dict[str, set]:
    """Per-account counterparty sets in the trailing window. We treat
    each account's outgoing counterparty as the receiver — proxied by
    the ``receiver_id`` column when populated, falling back to
    ``sender_id`` for cash-in rows (which represent who paid this
    account).
    """
    cur = conn.execute(
        """
        SELECT account_hash, sender_id, receiver_id, type
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= ?
        """,
        (agent_id, provider_id.value, since),
    )
    out: Dict[str, set] = {}
    for r in cur.fetchall():
        ah = r["account_hash"]
        if not ah:
            continue
        out.setdefault(ah, set())
        if r["type"] == "cash_out" and r["receiver_id"]:
            out[ah].add(r["receiver_id"])
        elif r["type"] == "cash_in" and r["sender_id"]:
            out[ah].add(r["sender_id"])
    return out


def co_activity_pairs(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
    window_seconds: int = 60,
) -> Dict[Tuple[str, str], int]:
    """For each pair of accounts on the same agent's books, count how
    often they were active within ``window_seconds`` of each other in
    the trailing window. Used by Detector 13 as the temporal co-activity
    linkage signal (proxy for same-device multi-accounting).
    """
    cur = conn.execute(
        """
        SELECT account_hash, ts
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= ?
          AND account_hash IS NOT NULL
        ORDER BY ts ASC
        """,
        (agent_id, provider_id.value, since),
    )
    by_account: Dict[str, List[datetime]] = {}
    for r in cur.fetchall():
        try:
            t = datetime.fromisoformat(r["ts"])
        except (TypeError, ValueError):
            continue
        by_account.setdefault(r["account_hash"], []).append(t)
    pairs: Dict[Tuple[str, str], int] = {}
    accounts = list(by_account.keys())
    for i in range(len(accounts)):
        for j in range(i + 1, len(accounts)):
            a, b = accounts[i], accounts[j]
            ta, tb = by_account[a], by_account[b]
            count = 0
            # Two-pointer sweep: count events on a that are within
            # window_seconds of some event on b.
            j_idx = 0
            for ai in ta:
                while j_idx < len(tb) and tb[j_idx] < ai:
                    j_idx += 1
                if j_idx < len(tb) and (tb[j_idx] - ai).total_seconds() <= window_seconds:
                    count += 1
                # also check the previous b-event
                if j_idx > 0 and (ai - tb[j_idx - 1]).total_seconds() <= window_seconds:
                    count += 1
            if count > 0:
                pairs[(a, b)] = count
    return pairs


def accounts_on_same_device(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    since: datetime,
) -> Dict[str, List[str]]:
    """For each ``device_hash`` seen on this (agent, provider) in the
    trailing window, return the list of ``account_hash`` values that
    transacted from that device.

    Used by Detector 13 (MULTI_ACCOUNT_LINKAGE) as the explicit
    device-match evidence. If two accounts share a single non-null
    ``device_hash`` it's the strongest possible signal of multi-accounting.

    Keys are device_hash values; values are distinct account_hash
    lists. Empty / NULL device_hash is omitted (those are proxy-fallback
    rows that all share the same deterministic hash anyway).
    """
    cur = conn.execute(
        """
        SELECT device_hash, account_hash
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= ?
          AND device_hash IS NOT NULL
        """,
        (agent_id, provider_id.value, since),
    )
    out: Dict[str, List[str]] = {}
    for r in cur.fetchall():
        dh = r["device_hash"]
        ah = r["account_hash"]
        if not dh or not ah:
            continue
        out.setdefault(dh, [])
        if ah not in out[dh]:
            out[dh].append(ah)
    # Only keep entries with >= 2 distinct accounts — singletons aren't
    # evidence of multi-accounting.
    return {dh: ahs for dh, ahs in out.items() if len(ahs) >= 2}


# -----------------------------
# Detector 14 — Graph community
# -----------------------------


def transaction_edges_for_graph(
    conn,
    since: datetime,
    agent_ids: Optional[List[str]] = None,
) -> List[Dict]:
    """Returns edges (source, target, weight) for the fraud-network
    graph. Nodes are (agent_id, account_hash) tuples; edges connect
    cash_in/cash_out flows where sender_id / receiver_id / account_hash
    are populated. Weight = number of transactions between the pair in
    the window.

    When ``agent_ids`` is given, only edges touching those agents are
    returned (used to scope per-request). Otherwise all edges are
    returned (used when computing global communities for the cross-agent
    network).
    """
    if agent_ids:
        placeholders = ",".join("?" for _ in agent_ids)
        cur = conn.execute(
            f"""
            SELECT agent_id, account_hash, sender_id, receiver_id, COUNT(*) AS cnt
            FROM transactions
            WHERE ts >= ?
              AND agent_id IN ({placeholders})
            GROUP BY agent_id, account_hash, sender_id, receiver_id
            """,
            [since, *agent_ids],
        )
    else:
        cur = conn.execute(
            """
            SELECT agent_id, account_hash, sender_id, receiver_id, COUNT(*) AS cnt
            FROM transactions
            WHERE ts >= ?
            GROUP BY agent_id, account_hash, sender_id, receiver_id
            """,
            (since,),
        )
    return [dict(r) for r in cur.fetchall()]


# -----------------------------
# Detector 15 — Post-flag churn
# -----------------------------


def recent_escalated_alerts(
    conn,
    since: datetime,
) -> List[Dict]:
    """AI-driven alerts escalated in the trailing window. We look at the
    ``alerts`` table directly (the same one the AI service writes to in
    ``alerts`` rows for some signals). Filter to those with
    ``severity IN ('high', 'critical')`` and a non-null ``agent_id``.
    """
    cur = conn.execute(
        """
        SELECT alert_id, agent_id, provider_id, type, severity, ts
        FROM alerts
        WHERE ts >= ?
          AND severity IN ('HIGH', 'CRITICAL')
          AND type IN (
              'VELOCITY_SPIKE', 'REPEATED_AMOUNT', 'STRUCTURING_PATTERN',
              'CIRCULAR_ACTIVITY', 'BALANCE_CONFLICT', 'ODD_HOUR_ACTIVITY',
              'IMPLAUSIBLE_TRAVEL', 'ABNORMAL_FAILURE_RATE', 'FAN_IN_PATTERN',
              'RATIO_DRIFT', 'CROSS_PROVIDER_TIMING',
              'COUNTERPARTY_CONCENTRATION', 'BEHAVIORAL_DISTANCE',
              'MULTI_ACCOUNT_LINKAGE', 'GRAPH_COMMUNITY', 'POST_FLAG_CHURN'
          )
        """,
        (since,),
    )
    return [dict(r) for r in cur.fetchall()]


def counterparties_of_agent(
    conn,
    agent_id: str,
    since: datetime,
) -> set:
    """First-degree counterparties of an agent — used to compute the
    watched set after a flag. Counterparty is proxied by account_hash
    (outgoing) and sender_id (incoming).
    """
    cur = conn.execute(
        """
        SELECT DISTINCT account_hash, sender_id
        FROM transactions
        WHERE agent_id = ?
          AND ts >= ?
        """,
        (agent_id, since),
    )
    out: set = set()
    for r in cur.fetchall():
        if r["account_hash"]:
            out.add(r["account_hash"])
        if r["sender_id"]:
            out.add(r["sender_id"])
    return out


def counterparty_activity_count(
    conn,
    counterparty: str,
    since: datetime,
) -> int:
    """Count of transactions touching a counterparty (as account_hash or
    sender_id) in the trailing window. Used for churn signal.
    """
    cur = conn.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM transactions
        WHERE (account_hash = ? OR sender_id = ?)
          AND ts >= ?
        """,
        (counterparty, counterparty, since),
    )
    row = cur.fetchone()
    return int(row["cnt"]) if row else 0


def counterparty_max_cashout(
    conn,
    counterparty: str,
    since: datetime,
    until: Optional[datetime] = None,
) -> float:
    """Max cash_out amount for a counterparty in the trailing window.
    Used for the "exit cash-out" subtype. When ``until`` is given, the
    window is half-open ``[since, until)`` — useful for computing the
    pre-flag baseline max separate from the post-flag recent max.
    """
    if until is None:
        cur = conn.execute(
            """
            SELECT COALESCE(MAX(amount), 0.0) AS m
            FROM transactions
            WHERE (account_hash = ? OR sender_id = ?)
              AND type = 'cash_out'
              AND status = 'success'
              AND ts >= ?
            """,
            (counterparty, counterparty, since),
        )
    else:
        cur = conn.execute(
            """
            SELECT COALESCE(MAX(amount), 0.0) AS m
            FROM transactions
            WHERE (account_hash = ? OR sender_id = ?)
              AND type = 'cash_out'
              AND status = 'success'
              AND ts >= ?
              AND ts < ?
            """,
            (counterparty, counterparty, since, until),
        )
    row = cur.fetchone()
    return float(row["m"]) if row else 0.0


# -----------------------------
# Detector 1 / 2 — VOLATILE-regime auto-tuning
# -----------------------------


def latest_regime_for_agent(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
) -> str:
    """Most recent regime logged for this (agent, provider). Returns
    ``"NORMAL"`` when the table has no rows for that pair — the safe
    default that preserves historical detector behaviour.

    Used by detect_velocity and detect_repeated_amounts to widen
    thresholds by 1.5× when the forecaster reports RegimeEnum.VOLATILE.
    """
    cur = conn.execute(
        """
        SELECT regime FROM regime_log
        WHERE agent_id = ? AND provider_id = ?
        ORDER BY computed_at DESC
        LIMIT 1
        """,
        (agent_id, provider_id.value),
    )
    row = cur.fetchone()
    return row["regime"] if row else "NORMAL"


def record_regime(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    regime: str,
    computed_at: str,
) -> None:
    """Insert one row into ``regime_log``. Idempotent on duplicate
    (agent, provider, computed_at) — handlers that re-run forecasts in
    the same minute will not flood the table."""
    conn.execute(
        """
        INSERT OR IGNORE INTO regime_log
          (agent_id, provider_id, regime, computed_at)
        VALUES (?, ?, ?, ?)
        """,
        (agent_id, provider_id.value, regime, computed_at),
    )


# -----------------------------
# Phase-7: anomaly outcomes + adaptive thresholds
# -----------------------------


def record_outcome(
    conn,
    anomaly_id: str,
    outcome: str,
    decided_by: Optional[str] = None,
    decided_at: Optional[str] = None,
    agent_id: Optional[str] = None,
    provider_id: Optional[str] = None,
    ai_type: Optional[str] = None,
    ai_score: Optional[float] = None,
    ai_version: Optional[str] = None,
) -> None:
    """Insert (or replace, since the same anomaly_id is the natural key)
    one row into ``anomaly_outcomes``. ``outcome`` must be one of
    ``confirmed`` | ``false_positive`` | ``inconclusive`` (the CHECK
    constraint enforces this). The trailing meta-dict columns are
    optional — callers may fill them in if they have the original
    anomaly object in hand, otherwise they stay NULL."""
    conn.execute(
        """
        INSERT OR REPLACE INTO anomaly_outcomes
          (anomaly_id, outcome, decided_by, decided_at,
           agent_id, provider_id, ai_type, ai_score, ai_version)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            anomaly_id,
            outcome,
            decided_by,
            decided_at,
            agent_id,
            provider_id,
            ai_type,
            ai_score,
            ai_version,
        ),
    )
    # SQLite default isolation requires an explicit commit for the row
    # to be visible to other connections; without this, a separate
    # sqlite3.connect() opened by tests wouldn't see the just-inserted
    # row. The router reads total_outcomes_30d in the same connection
    # so it sees it regardless, but we keep the behavior symmetric.
    conn.commit()


def outcomes_by_detector(
    conn,
    lookback_days: int = 30,
) -> Dict[str, Dict[str, int]]:
    """Aggregate outcomes from the trailing ``lookback_days`` days grouped
    by ``ai_type``. Returns a dict keyed by detector name; each value is
    ``{"confirmed": int, "false_positive": int, "inconclusive": int,
    "total": int}``. Detectors with zero outcomes are *absent* from the
    result — callers should treat missing keys as "no data, no movement"
    rather than 0/0 (which would NaN the precision)."""
    cur = conn.execute(
        f"""
        SELECT ai_type, outcome, COUNT(*) AS n
          FROM anomaly_outcomes
         WHERE decided_at >= datetime('now', ?)
        GROUP BY ai_type, outcome
        """,
        (f"-{lookback_days} days",),
    )
    out: Dict[str, Dict[str, int]] = {}
    for row in cur.fetchall():
        d = out.setdefault(row["ai_type"], {"total": 0,
                                            "confirmed": 0,
                                            "false_positive": 0,
                                            "inconclusive": 0})
        out_key = row["outcome"]
        if out_key not in d:
            continue
        d[out_key] = int(row["n"])
        d["total"] += int(row["n"])
    return out


def get_active_thresholds(conn) -> Dict[str, float]:
    """Read the per-detector multiplier map. Empty dict when the table is
    empty — every detector then uses its baseline constant."""
    cur = conn.execute("SELECT detector_name, multiplier FROM active_thresholds")
    return {row["detector_name"]: float(row["multiplier"]) for row in cur.fetchall()}


def set_active_thresholds(
    conn,
    thresholds: Dict[str, float],
    sample_size_by_detector: Dict[str, int],
    computed_at: str,
) -> None:
    """Idempotent write of the per-detector multiplier map. ``thresholds``
    is ``{detector: multiplier}``; missing detectors are *not* removed
    (a detector with no outcomes this cycle retains its previous
    multiplier). Values are written raw — callers should clamp."""
    rows = [
        (
            det,
            float(mult),
            int(sample_size_by_detector.get(det, 0)),
            computed_at,
        )
        for det, mult in thresholds.items()
    ]
    if not rows:
        return
    conn.executemany(
        """
        INSERT OR REPLACE INTO active_thresholds
          (detector_name, multiplier, sample_size, computed_at)
        VALUES (?, ?, ?, ?)
        """,
        rows,
    )
    conn.commit()
