"""CLI entry point.

Usage:
    python -m scripts.seed_synthetic_data \\
        --year 2026 --month 7 \\
        --db-path /path/to/output.sqlite
"""

from __future__ import annotations

import argparse
import os
import sqlite3
from pathlib import Path

# Set DB path BEFORE importing data_access (so connection.py picks it up).
import data_access.connection as db_conn_module  # noqa: F401
from data_access.synthetic_hourly import seed_month


SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT,
    status TEXT DEFAULT 'success'
);
CREATE TABLE IF NOT EXISTS balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE IF NOT EXISTS provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    type TEXT, severity TEXT, ts TEXT
);
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--month", type=int, required=True)
    ap.add_argument("--db-path", required=True)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    db_path = Path(args.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    os.environ["AI_SERVICE_DB_PATH"] = str(db_path)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    n = seed_month(conn, args.year, args.month, rng_seed=args.seed)
    print(f"Seeded {n:,} transactions into {db_path}")
    print(f"DB at: {db_path}")


if __name__ == "__main__":
    main()
