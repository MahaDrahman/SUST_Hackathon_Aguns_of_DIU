"""Verify the DAILY synthetic generator produces a sane dataset."""

import os
import sqlite3

import pytest

# Force in-memory DB.
os.environ["AI_SERVICE_DB_PATH"] = ":memory:"

from data_access import synthetic_daily  # noqa: E402


SCHEMA = """
CREATE TABLE transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT,
    status TEXT DEFAULT 'success'
);
CREATE TABLE balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
);
"""


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    yield c
    c.close()


def test_seed_month_writes_rows(conn):
    """A month of daily data should produce a reasonable number of rows."""
    n = synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=42)
    cur = conn.execute("SELECT COUNT(*) FROM transactions")
    assert cur.fetchone()[0] == n
    # Daily data: many agents × 4 providers × 31 days
    assert n > 0, f"Expected positive row count, got {n}"


def test_all_cash_out_type(conn):
    """All daily rows should be type='cash_out' (drain data)."""
    synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=42)
    cur = conn.execute("SELECT DISTINCT type FROM transactions")
    types = {row["type"] for row in cur.fetchall()}
    assert types == {"cash_out"}


def test_daily_amounts_positive(conn):
    """All daily amounts should be positive."""
    synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=42)
    cur = conn.execute("SELECT MIN(amount) AS mn, MAX(amount) AS mx FROM transactions")
    row = cur.fetchone()
    assert row["mn"] > 0
    assert row["mx"] > 0


def test_provider_feeds_present_for_all_providers(conn):
    synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=42)
    cur = conn.execute("SELECT DISTINCT provider_id FROM provider_feeds")
    pids = {row["provider_id"] for row in cur.fetchall()}
    for pid in ("bkash", "nagad", "rocket", "cash"):
        assert pid in pids


def test_determinism_with_same_seed(conn):
    """Same seed -> identical dataset."""
    a = synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=123)
    rows_a = list(conn.execute("SELECT tx_id, amount FROM transactions ORDER BY tx_id"))
    conn.executescript(
        "DELETE FROM transactions; DELETE FROM balances; DELETE FROM provider_feeds;"
    )
    b = synthetic_daily.seed_month(conn, year=2025, month=7, rng_seed=123)
    rows_b = list(conn.execute("SELECT tx_id, amount FROM transactions ORDER BY tx_id"))
    assert a == b
    assert [r["amount"] for r in rows_a] == [r["amount"] for r in rows_b]


def test_multi_month_seeding(conn):
    """Seeding multiple months should accumulate rows."""
    n1 = synthetic_daily.seed_month(conn, year=2025, month=1, rng_seed=42)
    n2 = synthetic_daily.seed_month(conn, year=2025, month=2, rng_seed=42)
    cur = conn.execute("SELECT COUNT(*) FROM transactions")
    total = cur.fetchone()[0]
    assert total == n1 + n2
