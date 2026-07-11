#!/usr/bin/env python3
"""Train Prophet models on synthetic MFS data.

Seeds 7 months of hourly transaction data (Jan-Jul 2025), fits a Prophet
model per (agent_id, provider_id), and caches the artifacts in
models_cache/ for the inference path to load at runtime.

Usage:
    pip install prophet pandas
    python train_prophet.py          # fits all 800+ agent-provider pairs
    python train_prophet.py --quick  # fits only 3 agents for testing

Requires: prophet >= 1.1.5, pandas, numpy
"""

from __future__ import annotations

import json
import logging
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("train_prophet")

# ---------------------------------------------------------------------------
# Database schema (mirrors conftest.py / seed_synthetic_data.py)
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    tx_id          TEXT PRIMARY KEY,
    agent_id       TEXT NOT NULL,
    provider_id    TEXT NOT NULL,
    ts             TEXT NOT NULL,           -- ISO-8601 UTC
    type           TEXT NOT NULL,           -- cash_in | cash_out | send | refill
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

# ---------------------------------------------------------------------------
# Prophet hyperparameters (from chunk 04 — pinned for reproducible ablation)
# ---------------------------------------------------------------------------
PROPHET_PARAMS = dict(
    daily_seasonality=True,
    weekly_seasonality=True,
    yearly_seasonality=False,
    seasonality_mode="additive",
    changepoint_prior_scale=0.05,
    seasonality_prior_scale=10.0,
    interval_width=0.80,
    uncertainty_samples=1000,
    mcmc_samples=0,
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR.parent / "data"
DB_PATH = BASE_DIR / "mfs_synthetic.sqlite"
MODELS_CACHE = BASE_DIR / "models_cache"


# ===========================================================================
# STEP 1 — Seed synthetic data
# ===========================================================================
def seed_database(db_path: Path, months: list[tuple[int, int]]) -> int:
    """Seed the SQLite DB with synthetic data for the given (year, month)
    pairs. Returns total transaction count."""

    # Import the synthetic generator from our package.
    sys.path.insert(0, str(BASE_DIR))
    from data_access.synthetic_hourly import seed_month  # type: ignore[import-untyped]

    if db_path.exists():
        log.warning("Removing existing DB: %s", db_path)
        db_path.unlink()

    log.info("Creating SQLite database at %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    total = 0
    for y, m in months:
        t0 = time.perf_counter()
        n = seed_month(conn, y, m, rng_seed=42)
        elapsed = time.perf_counter() - t0
        total += n
        log.info("  %d-%02d: %8d transactions (%5.1f s)", y, m, n, elapsed)

    conn.close()
    log.info("Seeded %d total transactions", total)
    return total


# ===========================================================================
# STEP 2 — Load hourly drain history from DB
# ===========================================================================
def load_hourly_drain(conn, agent_id: str, provider_id: str) -> list[dict]:
    """Return hourly cash-out drain for (agent, provider) as a list of
    {ds: datetime, y: float} dicts, oldest first.

    Drain = sum of `amount` for cash_out transactions in each hour bucket.
    """
    cur = conn.execute(
        """
        SELECT
            strftime('%Y-%m-%dT%H:00:00', ts) AS hour,
            COALESCE(SUM(amount), 0.0) AS drain
        FROM transactions
        WHERE agent_id = ?
          AND provider_id = ?
          AND type = 'cash_out'
          AND status = 'success'
        GROUP BY hour
        ORDER BY hour ASC
    """,
        (agent_id, provider_id),
    )

    rows = []
    for row in cur.fetchall():
        rows.append(
            {
                "ds": datetime.fromisoformat(row["hour"]),
                "y": float(row["drain"]),
            }
        )
    return rows


def db_size(conn) -> tuple[int, int, int, int]:
    """Return (n_tx, n_agents, n_providers, n_days) stats."""
    n_tx = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    n_agents = conn.execute(
        "SELECT COUNT(DISTINCT agent_id) FROM transactions"
    ).fetchone()[0]
    n_providers = conn.execute(
        "SELECT COUNT(DISTINCT provider_id) FROM transactions"
    ).fetchone()[0]
    n_days = conn.execute(
        "SELECT COUNT(DISTINCT date(ts)) FROM transactions"
    ).fetchone()[0]
    return n_tx, n_agents, n_providers, n_days


# ===========================================================================
# STEP 3 — Fit Prophet per (agent, provider)
# ===========================================================================
def train_and_cache(
    agent_id: str,
    provider_id: str,
    rows: list[dict],
    cache_dir: Path,
) -> dict | None:
    """Fit a Prophet model for one (agent, provider), save artifacts.

    Returns the meta dict, or None if data is too sparse.
    """
    import pandas as pd
    from prophet import Prophet  # type: ignore[import-untyped]

    if len(rows) < 24:
        log.debug(
            "  SKIP %s / %s — only %d hourly points", agent_id, provider_id, len(rows)
        )
        return None

    df = pd.DataFrame(rows)

    # Fit
    model = Prophet(**PROPHET_PARAMS)
    model.fit(df)

    # Save model artifact
    safe_agent = agent_id.replace("/", "_")
    safe_provider = provider_id.replace("/", "_")
    model_dir = cache_dir / safe_provider
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / f"{safe_agent}.json"
    model.model_to_json(str(model_path))

    # Build and save meta
    changepoints = [str(cp) for cp in model.changepoints]
    meta = {
        "agent_id": agent_id,
        "provider_id": provider_id,
        "fit_timestamp": datetime.now(timezone.utc).isoformat(),
        "n_points": int(len(df)),
        "history_max_ts": df["ds"].max().isoformat(),
        "changepoints": changepoints,
        "horizon_minutes": 360,
        "model_path": str(model_path),
    }
    meta_path = model_dir / f"{safe_agent}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return meta


# ===========================================================================
# STEP 4 — Main
# ===========================================================================
def main():
    import argparse

    ap = argparse.ArgumentParser(description="Train and cache Prophet models")
    ap.add_argument(
        "--quick", action="store_true", help="Train only 3 agents for faster testing"
    )
    ap.add_argument(
        "--db-path",
        type=str,
        default=None,
        help="Path to existing SQLite DB (skip seeding if exists)",
    )
    ap.add_argument(
        "--months",
        type=str,
        default="2025-01,2025-02,2025-03,2025-04,2025-05,2025-06,2025-07,2025-08,2025-09,2025-10,2025-11,2025-12",
        help="Comma-separated YYYY-MM pairs to seed",
    )
    ap.add_argument(
        "--skip-seed", action="store_true", help="Skip seeding; use existing --db-path"
    )
    args = ap.parse_args()

    # --- Resolve DB path ---
    if args.db_path:
        db_path = Path(args.db_path)
    else:
        db_path = DB_PATH

    # --- STEP 1: Seed ---
    if args.skip_seed and db_path.exists():
        log.info("Skipping seed (--skip-seed), using existing DB: %s", db_path)
    else:
        months_parsed: list[tuple[int, int]] = []
        for m_str in args.months.split(","):
            m_str = m_str.strip()
            parts = m_str.split("-")
            months_parsed.append((int(parts[0]), int(parts[1])))
        seed_database(db_path, months_parsed)

    # --- Connect ---
    log.info("Connecting to %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    n_tx, n_agents, n_providers, n_days = db_size(conn)
    log.info(
        "DB stats: %d transactions, %d agents, %d providers, %d days",
        n_tx,
        n_agents,
        n_providers,
        n_days,
    )

    # --- Load all (agent_id, provider_id) pairs ---
    cur = conn.execute("""
        SELECT DISTINCT agent_id, provider_id
        FROM transactions
        WHERE type = 'cash_out' AND status = 'success'
    """)
    pairs = [(r["agent_id"], r["provider_id"]) for r in cur.fetchall()]

    if args.quick:
        # Keep only agents AG-000, AG-001, AG-002 across all providers
        quick_agents = {f"AG-{i:03d}" for i in range(3)}
        pairs = [(a, p) for a, p in pairs if a in quick_agents]
        log.info("QUICK mode: training on %d (agent, provider) pairs", len(pairs))
    else:
        log.info("Training on %d (agent, provider) pairs", len(pairs))

    # --- Prepare models_cache ---
    MODELS_CACHE.mkdir(parents=True, exist_ok=True)
    (MODELS_CACHE / ".gitkeep").touch(exist_ok=True)

    # --- Import prophet (lazy so --help works without it) ---
    try:
        import pandas as pd  # noqa: F401 — ensures it's available
        from prophet import Prophet  # noqa: F401 — type check

        _HAS_PROPHET = True
    except ImportError as e:
        log.error("Missing dependency: %s", e)
        log.error("Install with: pip install prophet pandas")
        sys.exit(1)

    # --- STEP 3: Fit per pair ---
    t_start = time.perf_counter()
    fitted = 0
    skipped = 0
    failed = 0

    for i, (agent_id, provider_id) in enumerate(pairs):
        rows = load_hourly_drain(conn, agent_id, provider_id)
        if not rows or len(rows) < 24:
            skipped += 1
            if (i + 1) % 50 == 0:
                log.info(
                    "  progress: %d/%d (fitted=%d, skipped=%d, failed=%d)",
                    i + 1,
                    len(pairs),
                    fitted,
                    skipped,
                    failed,
                )
            continue

        t_fit = time.perf_counter()
        try:
            meta = train_and_cache(agent_id, provider_id, rows, MODELS_CACHE)
        except Exception as exc:
            log.warning("  FAIL %s / %s: %s", agent_id, provider_id, exc)
            failed += 1
            continue

        elapsed_fit = time.perf_counter() - t_fit
        if meta:
            fitted += 1
            log.info(
                "  [%d/%d] %s / %s — %d pts, %d changepoints (%5.1f s)",
                i + 1,
                len(pairs),
                agent_id,
                provider_id,
                meta["n_points"],
                len(meta["changepoints"]),
                elapsed_fit,
            )

        if (i + 1) % 50 == 0:
            log.info(
                "  progress: %d/%d (fitted=%d, skipped=%d, failed=%d)",
                i + 1,
                len(pairs),
                fitted,
                skipped,
                failed,
            )

    conn.close()
    elapsed = time.perf_counter() - t_start

    # --- Summary ---
    log.info("=" * 60)
    log.info("Training complete!")
    log.info("  Total pairs:     %d", len(pairs))
    log.info("  Fitted:          %d", fitted)
    log.info("  Skipped (sparse):%d", skipped)
    log.info("  Failed:          %d", failed)
    log.info(
        "  Elapsed:         %5.1f s  (%5.2f s per fit avg)",
        elapsed,
        elapsed / max(fitted, 1),
    )
    log.info("  Models cached:   %s", MODELS_CACHE)
    log.info("=" * 60)

    # List cache contents
    model_files = sorted(MODELS_CACHE.rglob("*.json"))
    log.info("Model artifacts written:")
    for f in model_files:
        log.info("  %s (%d KB)", f, f.stat().st_size // 1024)


# ===========================================================================
# Entry point
# ===========================================================================
if __name__ == "__main__":
    main()
