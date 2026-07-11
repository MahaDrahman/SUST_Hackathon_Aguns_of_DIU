"""DB connection lifecycle.

Two safety properties:
1. The AI service DB user has SELECT permission only. Enforced at the DB
   level by the migration script (separate repo concern), not by this code.
2. Connection is opened per-request via FastAPI dependency, closed at end.
   No long-lived process-wide connection that could leak across tests.
"""

import os
import sqlite3
from pathlib import Path
from typing import Iterator, Optional


DB_PATH_ENV = "AI_SERVICE_DB_PATH"
DEFAULT_DB_PATH = ":memory:"

# ---------------------------------------------------------------------------
# Schema for MFS transaction data (shared between seed scripts and service)
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    tx_id          TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    type           TEXT NOT NULL,
    amount         REAL NOT NULL,
    account_hash   TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'success'
);
CREATE INDEX IF NOT EXISTS ix_tx_agent_provider_ts
    ON transactions(agent_id, provider_id, ts);
CREATE TABLE IF NOT EXISTS balances (
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    current_balance REAL NOT NULL,
    PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE IF NOT EXISTS provider_feeds (
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,
    PRIMARY KEY (provider_id, ts)
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id       TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    type           TEXT NOT NULL,
    severity       TEXT NOT NULL,
    ts             TEXT NOT NULL
);
"""


def get_db_path() -> str:
    return os.environ.get(DB_PATH_ENV, DEFAULT_DB_PATH)


def create_db(db_path: str) -> None:
    """Create a fresh SQLite database with the MFS schema."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    conn.close()


def open_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Open a direct SQLite connection.

    Use this in scripts, tests, and any non-FastAPI context.
    Caller is responsible for closing the connection.
    """
    resolved = db_path if db_path is not None else get_db_path()
    conn = sqlite3.connect(resolved, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    return conn


def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a DB connection for FastAPI ``Depends()``.

    Opens from the env-configured path, closes on teardown.
    """
    resolved = get_db_path()
    conn = sqlite3.connect(resolved, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
