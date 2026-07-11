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
