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
            ("AG-014", "bkash", "2026-07-11T16:00:00", 8000.0),
            ("AG-014", "nagad", "2026-07-11T16:00:00", 95000.0),
            ("AG-014", "rocket", "2026-07-11T16:00:00", 47000.0),
            ("AG-014", "cash", "2026-07-11T16:00:00", 50000.0),
        ],
    )
    return db_conn
