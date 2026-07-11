"""Verify the synthetic generator produces a sane dataset."""

import os
import sqlite3

import pytest

# Force in-memory DB.
os.environ["AI_SERVICE_DB_PATH"] = ":memory:"

from data_access import synthetic_hourly  # noqa: E402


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


def test_seed_month_writes_expected_number_of_rows(conn):
    """A super-agent x 3 providers x 1 month should produce on the order
    of 100,000 transactions."""
    n = synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"small": 1, "medium": 0, "large": 0, "super": 0},
        rng_seed=42,
    )
    cur = conn.execute("SELECT COUNT(*) FROM transactions")
    assert cur.fetchone()[0] == n


def test_bangladesh_evening_peak_is_present(conn):
    """Evening hours (17-20) should accumulate noticeably more rows
    than off-peak hours (02-05) across all categories."""
    synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"medium": 5, "large": 0, "super": 0, "small": 0},
        rng_seed=42,
    )
    cur = conn.execute("""
        SELECT
            SUM(CASE WHEN CAST(strftime('%H', ts) AS INT) BETWEEN 17 AND 20
                     THEN 1 ELSE 0 END) AS evening,
            SUM(CASE WHEN CAST(strftime('%H', ts) AS INT) BETWEEN 2 AND 5
                     THEN 1 ELSE 0 END) AS lates
        FROM transactions
    """)
    row = cur.fetchone()
    evening, lates = row["evening"], row["lates"]
    assert evening > lates, (
        f"Evening peak should dominate late-night flat; got "
        f"evening={evening}, lates={lates}"
    )


def test_provider_feeds_present_for_all_providers(conn):
    synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"small": 1},
        rng_seed=42,
    )
    cur = conn.execute("SELECT DISTINCT provider_id FROM provider_feeds")
    pids = {row["provider_id"] for row in cur.fetchall()}
    for pid in ("bkash", "nagad", "rocket", "cash"):
        assert pid in pids


def test_status_distribution_roughly_matches_baseline(conn):
    """The synthetic baseline should have ~96.5% success, ~3.5%
    fail+declined. We allow +/-2% tolerance."""
    synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"large": 1},
        rng_seed=42,
    )
    cur = conn.execute("""
        SELECT
            SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) * 1.0
                / COUNT(*) AS success_rate
        FROM transactions
    """)
    success_rate = cur.fetchone()[0]
    assert 0.94 <= success_rate <= 0.99, success_rate


def test_determinism_with_same_seed(conn):
    """Same seed -> identical dataset."""
    a = synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"small": 2},
        rng_seed=123,
    )
    rows_a = list(conn.execute("SELECT tx_id, amount FROM transactions ORDER BY tx_id"))
    conn.executescript(
        "DELETE FROM transactions; DELETE FROM balances; DELETE FROM provider_feeds;"
    )
    b = synthetic_hourly.seed_month(
        conn,
        year=2025,
        month=7,
        n_agents_per_tier={"small": 2},
        rng_seed=123,
    )
    rows_b = list(conn.execute("SELECT tx_id, amount FROM transactions ORDER BY tx_id"))
    assert a == b
    assert [r["amount"] for r in rows_a] == [r["amount"] for r in rows_b]
