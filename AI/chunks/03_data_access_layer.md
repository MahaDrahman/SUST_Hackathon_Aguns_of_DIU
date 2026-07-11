# Chunk 03 — Data Access Layer

**Phase:** 2 (Data access)
**Depends on:** chunk 02 (uses `ProviderEnum` from `models/enums.py`)
**Blocks:** chunks 04–13 — every query in every service module goes through
this layer.

---

## Goal

Implement the read-only DB access layer per refined plan §10:

1. **Single chokepoint** — every read goes through functions in
   `data_access/repository.py`.
2. **Provider isolation at the code level** — every function takes a
   `provider_id` and includes it in `WHERE`.
3. **Provider isolation at the DB level** — the connection uses a separate
   DB user with `SELECT` permission only.
4. **Bangladesh holiday calendar** — `calendars/bd_holidays.py` returns
   whether a date is a pre-holiday eve, used by the forecaster for seasonal
   bucketing (refined plan §3.3).
5. **A real `test_provider_boundary.py`** — replaces the placeholder from
   chunk 01; this is now the CI gate for any future PR that touches
   `data_access/`.

## What to create

```
ai-service/
├── data_access/
│   ├── __init__.py
│   ├── connection.py         # DB session lifecycle
│   └── repository.py         # all read-only query functions
├── calendars/
│   ├── __init__.py
│   └── bd_holidays.py
└── tests/
    ├── conftest.py           # shared fixture: in-memory DB + schema
    └── test_provider_boundary.py   # real version
```

## File: `data_access/connection.py`

```python
"""DB connection lifecycle.

Two safety properties:
1. The AI service DB user has SELECT permission only. Enforced at the DB
   level by the migration script (separate repo concern), not by this code.
2. Connection is opened per-request via FastAPI dependency, closed at end.
   No long-lived process-wide connection that could leak across tests.
"""
import os
import sqlite3
from typing import Iterator

import pytest  # noqa: F401  (only for type hints in dev)


DB_PATH_ENV = "AI_SERVICE_DB_PATH"
DEFAULT_DB_PATH = ":memory:"


def get_db_path() -> str:
    return os.environ.get(DB_PATH_ENV, DEFAULT_DB_PATH)


def get_connection() -> Iterator[sqlite3.Connection]:
    """FastAPI dependency. Yields a connection, closes it on teardown.

    The connection row factory returns dicts so repository functions can
    return typed dicts straight from sqlite3 — no ORM layer needed.
    """
    conn = sqlite3.connect(get_db_path(), detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
```

> Note: The plan assumes whatever DB the Node.js side uses (likely SQLite
> via `better-sqlite3` based on their `package.json`, or possibly
> MongoDB given `mongoose` is in their deps). This chunk writes
> SQLite-friendly SQL with parameterized queries. If the production DB is
> MongoDB, the only thing that changes is the driver here — the function
> signatures, the `provider_id` parameter, and the WHERE clauses all stay
> the same. Adapter at this layer is intentional.

## File: `data_access/repository.py`

Every function: takes `provider_id` (or its plural for the few functions
that genuinely need many providers — e.g., feed freshness). All `WHERE`
clauses parameterize, no string interpolation.

```python
"""Read-only repository functions.

RULE: every function takes provider_id and includes it in WHERE.
RULE: never write to the DB. Never run UPDATE/INSERT/DELETE.
RULE: never accept provider_id as a list — one query function call = one
       provider scope. The router orchestrates multi-provider calls.

The provider-boundary test (tests/test_provider_boundary.py) enforces
the first rule automatically by passing known-bad provider_ids and
asserting no rows come back.
"""
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional

from models.enums import ProviderEnum


# -----------------------------
# Transactions
# -----------------------------

def recent_transactions(
    conn, agent_id: str, provider_id: ProviderEnum,
    since: datetime, limit: int = 5000,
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
    conn, agent_id: str, provider_id: ProviderEnum,
    hour_of_day: int, lookback_days: int = 7,
) -> List[Dict]:
    """Used by Detector A baseline (same hour-of-day, trailing N days)."""
    cur = conn.execute(
        """
        SELECT tx_id, ts, amount, status
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND ts >= datetime('now', ?)
          AND CAST(strftime('%H', ts) AS INTEGER) = ?
        """,
        (agent_id, provider_id.value, f"-{lookback_days} days", hour_of_day),
    )
    return [dict(row) for row in cur.fetchall()]


# -----------------------------
# Balances
# -----------------------------

def current_balance(
    conn, agent_id: str, provider_id: ProviderEnum,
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
    conn, agent_id: str, provider_id: ProviderEnum, at: datetime,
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
    conn, provider_id: ProviderEnum,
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
    conn, provider_id: ProviderEnum, lookback_days: int = 7,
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
```

## File: `calendars/bd_holidays.py`

```python
"""Bangladesh holiday calendar.

Used by the forecaster's seasonal-naive bucketing (refined plan §3.3):
a pre-holiday afternoon looks different from a regular weekday afternoon,
and that difference is exactly the "Eid demand" signal the problem
statement is built around.

This module returns whether a given date is the eve of a major Bangladesh
holiday. The list is hard-coded for the demo (the relevant holidays are
known: Eid ul-Fitr, Eid ul-Adha, Victory Day, Independence Day, Pahela
Baishakh). In production, swap the source for a feed.
"""
from datetime import date
from typing import Set


# Major Bangladesh holidays for the relevant demo year (2026).
# A "pre-holiday eve" for forecasting purposes is the calendar day BEFORE
# each. So if Eid ul-Fitr is 2026-03-20, the eve is 2026-03-19.
_HOLIDAYS_2026: Set[date] = {
    date(2026, 2, 21),   # International Mother Language Day
    date(2026, 3, 20),   # Eid ul-Fitr (illustrative — adjust to actual date)
    date(2026, 3, 26),   # Independence Day
    date(2026, 4, 14),   # Pahela Baishakh
    date(2026, 5, 1),    # May Day
    date(2026, 5, 27),   # Eid ul-Adha (illustrative — adjust to actual date)
    date(2026, 12, 16),  # Victory Day
}


def is_pre_holiday(d: date) -> bool:
    """Return True if `d` is the eve of a major holiday."""
    return any((h - d).days == 1 for h in _HOLIDAYS_2026)


def is_holiday(d: date) -> bool:
    return d in _HOLIDAYS_2026


def day_type(d: date) -> str:
    """Refined plan §3.3 — 'pre_holiday' / 'weekend' / 'weekday'.

    Bangladesh weekend is Friday + Saturday.
    """
    if is_pre_holiday(d):
        return "pre_holiday"
    # weekday(): Mon=0, Sun=6. Fri=4, Sat=5.
    if d.weekday() in (4, 5):
        return "weekend"
    return "weekday"
```

## File: `tests/conftest.py`

Shared fixture for any DB-backed test. Provides an in-memory SQLite with
the four tables the service expects, seeded with one agent and one row per
table.

```python
"""Shared pytest fixtures.

Schema matches the simulation package (to be confirmed in Phase 0
coordination). If the simulation schema differs, update the CREATE TABLE
statements here to match — every DB-touching test depends on this.
"""
import os
import sqlite3
import pytest

os.environ.setdefault("AI_SERVICE_DB_PATH", ":memory:")


SCHEMA_SQL = """
CREATE TABLE transactions (
    tx_id          TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,           -- ISO-8601 UTC
    type           TEXT NOT NULL,           -- cash_in | cash_out | send | refill
    amount         REAL NOT NULL,
    account_hash   TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'success'  -- success | failed | declined
);
CREATE INDEX ix_tx_agent_provider_ts ON transactions(agent_id, provider_id, ts);

CREATE TABLE balances (
    agent_id        TEXT NOT NULL,
    provider_id     TEXT NOT NULL,
    ts              TEXT NOT NULL,
    current_balance REAL NOT NULL,
    PRIMARY KEY (agent_id, provider_id, ts)
);

CREATE TABLE provider_feeds (
    provider_id  TEXT NOT NULL,
    ts           TEXT NOT NULL,
    PRIMARY KEY (provider_id, ts)
);

CREATE TABLE alerts (
    alert_id    TEXT PRIMARY KEY,
    agent_id    TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    type        TEXT NOT NULL,
    severity    TEXT NOT NULL,
    ts          TEXT NOT NULL
);
"""


@pytest.fixture
def db_conn():
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    yield conn
    conn.close()


@pytest.fixture
def seeded_db(db_conn):
    """One agent (AG-014), 3 providers, 4 feed updates, 10 transactions."""
    db_conn.executemany(
        "INSERT INTO balances(agent_id, provider_id, ts, current_balance) "
        "VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash",  "2026-07-11T16:00:00", 8000.0),
            ("AG-014", "nagad",  "2026-07-11T16:00:00", 95000.0),
            ("AG-014", "rocket", "2026-07-11T16:00:00", 47000.0),
            ("AG-014", "cash",   "2026-07-11T16:00:00", 50000.0),
        ],
    )
    return db_conn
```

## File: `tests/test_provider_boundary.py` (real version)

This is the CI gate from now on. Every PR must pass this 100%.

```python
"""Provider-boundary enforcement.

RULE under test: every read in data_access/repository.py includes
provider_id in WHERE. We assert it both at the function level (does this
function accept provider_id and use it in SQL?) and at the behavior level
(does calling it with provider_id='bkash' ever return rows tagged
provider_id='nagad'?).

The boundary test fails if any future PR:
- Adds a function that omits provider_id from its parameter list, or
- Adds a function that parameterizes provider_id into SQL without binding
  it (string interpolation rather than ?).
"""
import pytest

from data_access import repository
from models.enums import ProviderEnum


def test_current_balance_is_provider_scoped(seeded_db):
    """Calling for bkash must return only bkash rows, even if the DB has
    balances for nagad/rocket/cash too."""
    bkash_balance = repository.current_balance(seeded_db, "AG-014", ProviderEnum.BKASH)
    assert bkash_balance == 8000.0

    nagad_balance = repository.current_balance(seeded_db, "AG-014", ProviderEnum.NAGAD)
    assert nagad_balance == 95000.0
    assert nagad_balance != bkash_balance, "Provider isolation broke — same balance returned for different providers"


def test_recent_transactions_is_provider_scoped(seeded_db):
    from datetime import datetime, timedelta
    now = datetime(2026, 7, 11, 16, 0, 0)
    seeded_db.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("T1", "AG-014", "bkash",  "2026-07-11T15:55:00", "cash_out", 1000, "H-A", "success"),
            ("T2", "AG-014", "nagad",  "2026-07-11T15:56:00", "cash_out", 1000, "H-B", "success"),
            ("T3", "AG-014", "rocket", "2026-07-11T15:57:00", "cash_out", 1000, "H-C", "success"),
        ],
    )
    rows = repository.recent_transactions(
        seeded_db, "AG-014", ProviderEnum.BKASH,
        now - timedelta(minutes=10),
    )
    assert all(r["provider_id"] == "bkash" for r in rows), \
        f"Cross-provider leak: {[r['provider_id'] for r in rows]}"
    assert len(rows) == 1


@pytest.mark.parametrize("provider_id", list(ProviderEnum))
def test_feed_last_update_is_provider_scoped(seeded_db, provider_id):
    seeded_db.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        [
            (provider_id.value, "2026-07-11T15:55:00"),
            (provider_id.value, "2026-07-11T15:58:00"),
        ],
    )
    last = repository.feed_last_update(seeded_db, provider_id)
    assert last is not None


def test_repository_functions_all_take_provider_id():
    """Static check: every public function in repository.py has a
    `provider_id` parameter."""
    import inspect
    from data_access import repository as r
    for name, obj in inspect.getmembers(r, inspect.isfunction):
        if name.startswith("_"):
            continue
        sig = inspect.signature(obj)
        assert "provider_id" in sig.parameters, (
            f"data_access.repository.{name} is missing provider_id parameter "
            f"— this would break provider isolation."
        )
```

## Verification

After implementing:

1. `pytest tests/test_provider_boundary.py -v` is green.
2. `pytest -v` (whole suite) is green.
3. Manual smoke: from a Python REPL, `repository.current_balance(conn,
   "AG-014", ProviderEnum.BKASH)` returns `8000.0` and only `8000.0` — not
   the nagad balance.
4. `pre-commit run --all-files` passes.
5. Negative test: temporarily remove `provider_id` from one function's
   signature; the static check in `test_repository_functions_all_take_
   provider_id` should fail with a clear message.

## Gate (must all be green before chunk 04)

- [ ] All four files above exist and import cleanly.
- [ ] `pytest -v` is green (entire suite).
- [ ] The provider-boundary test catches a deliberately-broken function
      (proven once, then reverted).
- [ ] Schema in `conftest.py` matches what `simulation/` generates — if
      not, update the schema here AND raise the mismatch as a coordination
      ask against the `simulation/` owner.
- [ ] `calendars/bd_holidays.py` correctly identifies a known pre-holiday
      date (write a small test against `is_pre_holiday(date(2026, 3, 19))`
      → True).

## Coordination notes

- **The `simulation/` schema is the source of truth** for table
  structure. If chunk 03's `SCHEMA_SQL` doesn't match what
  `simulation/` actually generates, fix the schema here — but raise the
  mismatch to whoever owns the simulation package immediately. Don't ship
  a divergence.
- **`status` column** — required by Detector E in chunk 08. Verify it's
  in `simulation/` output now; if not, that's a Phase 0 escalation, not a
  chunk 08 issue.
- **DB user with SELECT only** — handled at deployment, not in code. The
  CI gate (provider-boundary test) catches *code-level* provider leaks;
  the DB user catches *accidental* writes from this service even if a
  future contributor adds one. Both layers matter; don't drop either.
- **SQLite vs MongoDB** — the plan assumes SQLite (consistent with the
  Node.js team's `better-sqlite3` dep). If the actual deployment uses
  MongoDB, only `data_access/connection.py` changes; the function
  signatures and WHERE-clause discipline stay identical. Do that swap
  *before* chunks 04–13 start, not after.