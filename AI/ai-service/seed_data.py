#!/usr/bin/env python3
"""Seed synthetic daily MFS data into SQLite.

No training, no models — just fast data generation for development
and testing.  The EWMA forecaster reads this data directly at runtime.

Usage:
    python seed_data.py                  # seed Jan–Dec 2025 into mfs_synthetic.sqlite
    python seed_data.py --months 2025-01,2025-06  # specific months
    python seed_data.py --db-path other.sqlite     # custom DB path
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

_HERE = Path(__file__).resolve().parent


# Minimal progress bar
class _Bar:
    def __init__(self, total: int, label: str = ""):
        self.total = max(total, 1)
        self.done = 0
        self.label = label
        self.t0 = time.perf_counter()

    def update(self, n: int = 1):
        self.done = min(self.done + n, self.total)
        elapsed = time.perf_counter() - self.t0
        rate = self.done / elapsed if elapsed > 0 else 0
        eta = (self.total - self.done) / rate if rate > 0 else 0
        pct = 100 * self.done / self.total
        bar_len = 30
        filled = int(bar_len * self.done / self.total)
        bar = "█" * filled + "░" * (bar_len - filled)
        sys.stdout.write(
            f"\r  {self.label} |{bar}| {self.done}/{self.total} "
            f"[{pct:.1f}%] {rate:.1f}/s ETA {eta:.0f}s  "
        )
        sys.stdout.flush()

    def finish(self):
        self.done = self.total
        self.update(0)
        print(" done")


def seed(db_path: Path, months: list[tuple[int, int]]) -> int:
    """Seed DAILY transaction data into SQLite. Returns total rows."""
    import sqlite3

    from data_access.connection import create_db
    from data_access.synthetic_daily import seed_month

    if db_path.exists():
        db_path.unlink()

    create_db(str(db_path))
    conn = sqlite3.connect(str(db_path))
    total = 0

    print("\nSeeding DAILY data")
    print(f"  DB:     {db_path}")
    print(
        f"  Months: {len(months)} ({months[0][0]}-{months[0][1]:02d} → {months[-1][0]}-{months[-1][1]:02d})"
    )
    print()

    bar = _Bar(len(months), "Seeding")
    for y, m in months:
        n = seed_month(conn, y, m, rng_seed=42)
        total += n
        bar.update()
    bar.finish()

    # Stats
    cur = conn.execute("SELECT COUNT(*) FROM transactions")
    tx_count = cur.fetchone()[0]
    cur = conn.execute("SELECT COUNT(DISTINCT agent_id) FROM transactions")
    agent_count = cur.fetchone()[0]
    cur = conn.execute("SELECT MIN(ts), MAX(ts) FROM transactions")
    min_ts, max_ts = cur.fetchone()
    cur = conn.execute("SELECT COUNT(DISTINCT date(ts)) FROM transactions")
    days_count = cur.fetchone()[0]

    print(f"\n  ✓ {tx_count:,} daily rows ({days_count} days × {agent_count} agents)")
    print(f"    Range: {min_ts[:10]} → {max_ts[:10]}")
    print("    Each row = one (agent, provider, day) cash_out total")

    conn.close()
    return total


def main():
    p = argparse.ArgumentParser(description="Seed synthetic daily MFS data")
    p.add_argument("--db-path", type=Path, default=_HERE / "mfs_synthetic.sqlite")
    p.add_argument(
        "--months",
        type=str,
        default=None,
        help="Comma-separated YYYY-MM pairs, e.g. '2025-01,2025-06'",
    )
    args = p.parse_args()

    if args.months:
        months = []
        for part in args.months.split(","):
            y, m = part.strip().split("-")
            months.append((int(y), int(m)))
    else:
        months = [(2025, m) for m in range(1, 13)]

    print("=" * 50)
    print("Synthetic Data Seeder (Daily)")
    print("=" * 50)

    t0 = time.perf_counter()
    total = seed(args.db_path, months)
    elapsed = time.perf_counter() - t0

    print(f"\n  Total rows: {total:,}")
    print(f"  Time:       {elapsed:.2f}s")
    print(f"\nDone. Data at: {args.db_path}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    main()
