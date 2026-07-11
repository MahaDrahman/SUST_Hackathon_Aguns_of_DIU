#!/usr/bin/env python3
"""Train Prophet models on synthetic MFS data.

Seeds 12 months of hourly transaction data (Jan-Dec 2025), fits a Prophet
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
# Progress helpers (no external dependency)
# ---------------------------------------------------------------------------
class ProgressBar:
    """Simple terminal progress bar with ETA."""

    def __init__(self, total: int, label: str = "", width: int = 40):
        self.total = total
        self.label = label
        self.width = width
        self.done = 0
        self.start = time.perf_counter()
        self._print(0)

    def update(self, n: int = 1):
        self.done += n
        self._print(n)

    def _print(self, _step: int):
        elapsed = time.perf_counter() - self.start
        pct = self.done / max(self.total, 1)
        filled = int(self.width * pct)
        bar = "█" * filled + "░" * (self.width - filled)
        if self.done > 0 and self.done < self.total:
            eta = elapsed / self.done * (self.total - self.done)
            eta_str = _fmt_duration(eta)
        elif self.done >= self.total:
            eta_str = "done"
        else:
            eta_str = "??:??"
        rate = self.done / max(elapsed, 0.001)
        sys.stderr.write(
            f"\r  {self.label} |{bar}| {self.done}/{self.total} "
            f"[{pct:5.1%}] {rate:.1f}/s ETA {eta_str}  "
        )
        sys.stderr.flush()
        if self.done >= self.total:
            sys.stderr.write("\n")


def _fmt_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h}h{m:02d}m"
    return f"{m}m{s:02d}s"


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

    sys.path.insert(0, str(BASE_DIR))
    from data_access.synthetic_hourly import seed_month  # type: ignore[import-untyped]

    if db_path.exists():
        log.warning("Removing existing DB: %s", db_path)
        db_path.unlink()

    log.info("=" * 60)
    log.info("STEP 1/3 — Seeding synthetic data")
    log.info("  DB path:  %s", db_path)
    log.info(
        "  Months:   %d (%s to %s)",
        len(months),
        f"{months[0][0]}-{months[0][1]:02d}",
        f"{months[-1][0]}-{months[-1][1]:02d}",
    )
    log.info("=" * 60)

    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)

    total = 0
    bar = ProgressBar(len(months), label="Seeding")
    for y, m in months:
        n = seed_month(conn, y, m, rng_seed=42)
        total += n
        bar.update()
    conn.close()

    log.info("  ✓ Seeded %s transactions across %d months", f"{total:,}", len(months))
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


def log_db_stats(conn):
    """Log comprehensive database statistics."""
    n_tx, n_agents, n_providers, n_days = db_size(conn)

    # Per-provider breakdown
    cur = conn.execute("""
        SELECT provider_id,
               COUNT(*) as n_tx,
               COUNT(DISTINCT agent_id) as n_agents,
               ROUND(SUM(amount), 0) as total_amount
        FROM transactions
        GROUP BY provider_id
        ORDER BY n_tx DESC
    """)
    provider_stats = cur.fetchall()

    # Status breakdown
    cur = conn.execute("""
        SELECT status, COUNT(*) as n
        FROM transactions
        GROUP BY status
        ORDER BY n DESC
    """)
    status_stats = cur.fetchall()

    # Type breakdown
    cur = conn.execute("""
        SELECT type, COUNT(*) as n, ROUND(SUM(amount), 0) as total
        FROM transactions
        GROUP BY type
        ORDER BY n DESC
    """)
    type_stats = cur.fetchall()

    log.info("=" * 60)
    log.info("Database Statistics")
    log.info("-" * 60)
    log.info("  Total transactions:  %s", f"{n_tx:,}")
    log.info("  Unique agents:       %d", n_agents)
    log.info("  Unique providers:    %d", n_providers)
    log.info("  Date range:          %d days", n_days)
    log.info("")

    log.info("  Per-Provider Breakdown:")
    for row in provider_stats:
        log.info(
            "    %-12s  %s tx  %d agents  ৳%s",
            row["provider_id"],
            f"{row['n_tx']:,}",
            row["n_agents"],
            f"{row['total_amount']:,.0f}",
        )
    log.info("")

    log.info("  Per-Status Breakdown:")
    for row in status_stats:
        pct = row["n"] / max(n_tx, 1) * 100
        log.info("    %-12s  %s tx  (%5.1f%%)", row["status"], f"{row['n']:,}", pct)
    log.info("")

    log.info("  Per-Type Breakdown:")
    for row in type_stats:
        pct = row["n"] / max(n_tx, 1) * 100
        log.info(
            "    %-12s  %s tx  ৳%s  (%5.1f%%)",
            row["type"],
            f"{row['n']:,}",
            f"{row['total_amount']:,.0f}",
            pct,
        )
    log.info("=" * 60)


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
    from prophet.serialize import model_to_json as _model_to_json

    if len(rows) < 24:
        return None

    df = pd.DataFrame(rows)

    # Fit
    model = Prophet(**PROPHET_PARAMS)
    model.fit(df, show_progress=False)

    # Save model artifact
    safe_agent = agent_id.replace("/", "_")
    safe_provider = provider_id.replace("/", "_")
    model_dir = cache_dir / safe_provider
    model_dir.mkdir(parents=True, exist_ok=True)
    model_path = model_dir / f"{safe_agent}.json"
    model_path.write_text(_model_to_json(model), encoding="utf-8")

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

    overall_start = time.perf_counter()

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
    log.info("")
    log.info("Connecting to %s", db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row

    # --- DB Stats ---
    log_db_stats(conn)

    # --- Load all (agent_id, provider_id) pairs ---
    log.info("")
    log.info("STEP 2/3 — Discovering (agent, provider) pairs with cash_out data")
    cur = conn.execute("""
        SELECT DISTINCT agent_id, provider_id
        FROM transactions
        WHERE type = 'cash_out' AND status = 'success'
    """)
    pairs = [(r["agent_id"], r["provider_id"]) for r in cur.fetchall()]

    if args.quick:
        quick_agents = {f"AG-{i:03d}" for i in range(3)}
        pairs = [(a, p) for a, p in pairs if a in quick_agents]
        log.info("  QUICK mode: training on %d pairs", len(pairs))
    else:
        log.info("  Found %d (agent, provider) pairs", len(pairs))

    # Group pairs by provider for progress reporting
    provider_pairs: dict[str, list[str]] = {}
    for agent_id, provider_id in pairs:
        provider_pairs.setdefault(provider_id, []).append(agent_id)

    log.info("")
    log.info("  Provider distribution:")
    for pid in sorted(provider_pairs.keys()):
        log.info("    %-12s  %d agents", pid, len(provider_pairs[pid]))

    # --- Prepare models_cache ---
    MODELS_CACHE.mkdir(parents=True, exist_ok=True)
    (MODELS_CACHE / ".gitkeep").touch(exist_ok=True)

    # --- Import prophet (lazy so --help works without it) ---
    try:
        import pandas as pd  # noqa: F401
        from prophet import Prophet  # noqa: F401

        _HAS_PROPHET = True
    except ImportError as e:
        log.error("Missing dependency: %s", e)
        log.error("Install with: pip install prophet pandas")
        sys.exit(1)

    # --- STEP 3: Fit per pair ---
    log.info("")
    log.info("=" * 60)
    log.info("STEP 3/3 — Training Prophet models")
    log.info("  Seasonality:  additive (handles zero-traffic hours)")
    log.info("  Horizon:      6 hours (360 min)")
    log.info("  Interval:     80%% PI")
    log.info("  Min history:  24 hourly points")
    log.info("=" * 60)

    t_start = time.perf_counter()
    fitted = 0
    skipped = 0
    failed = 0
    provider_results: dict[str, dict] = {}  # per-provider stats

    bar = ProgressBar(len(pairs), label="Training")

    for i, (agent_id, provider_id) in enumerate(pairs):
        rows = load_hourly_drain(conn, agent_id, provider_id)
        if not rows or len(rows) < 24:
            skipped += 1
            _update_provider_stats(provider_results, provider_id, skipped=True)
            bar.update()
            continue

        t_fit = time.perf_counter()
        try:
            meta = train_and_cache(agent_id, provider_id, rows, MODELS_CACHE)
        except Exception as exc:
            log.warning("  ✗ %s / %s: %s", agent_id, provider_id, exc)
            failed += 1
            _update_provider_stats(provider_results, provider_id, failed=True)
            bar.update()
            continue

        elapsed_fit = time.perf_counter() - t_fit
        if meta:
            fitted += 1
            _update_provider_stats(
                provider_results,
                provider_id,
                fitted=True,
                n_points=meta["n_points"],
                n_changepoints=len(meta["changepoints"]),
                fit_time=elapsed_fit,
            )
        bar.update()

    conn.close()
    elapsed = time.perf_counter() - t_start

    # --- Per-Provider Summary ---
    _log_provider_summary(provider_results)

    # --- Overall Summary ---
    avg_fit = elapsed / max(fitted, 1)
    log.info("=" * 60)
    log.info("Training Complete!")
    log.info("-" * 60)
    log.info("  Total pairs:      %d", len(pairs))
    log.info("  Fitted:           %d  ✓", fitted)
    log.info("  Skipped (sparse): %d  ⏭", skipped)
    log.info("  Failed:           %d  ✗", failed)
    log.info("  Total elapsed:    %s", _fmt_duration(elapsed))
    log.info("  Avg fit time:     %.2fs per model", avg_fit)
    log.info("  Models directory: %s", MODELS_CACHE)
    log.info("=" * 60)

    # --- List model files ---
    model_files = sorted(MODELS_CACHE.rglob("*.json"))
    meta_files = sorted(MODELS_CACHE.rglob("*.meta.json"))
    total_size = sum(f.stat().st_size for f in model_files + meta_files)
    log.info("")
    log.info(
        "Cached artifacts: %d model files + %d meta files (%s total)",
        len(model_files),
        len(meta_files),
        _fmt_bytes(total_size),
    )

    # List per-provider
    provider_dirs = sorted(
        d for d in MODELS_CACHE.iterdir() if d.is_dir() and not d.name.startswith(".")
    )
    for pd_dir in provider_dirs:
        models = list(pd_dir.glob("*.json"))
        size = sum(f.stat().st_size for f in models)
        log.info("  %-12s  %3d models  %s", pd_dir.name, len(models), _fmt_bytes(size))

    # --- Performance rating ---
    log.info("")
    if fitted > 0:
        tx_per_sec = fitted / avg_fit if avg_fit > 0 else 0
        if avg_fit < 0.5:
            log.info("  ⚡ Excellent: %.1f models/sec", tx_per_sec)
        elif avg_fit < 2.0:
            log.info("  ✓ Good: %.1f models/sec", tx_per_sec)
        elif avg_fit < 5.0:
            log.info("  ⏳ Moderate: %.1f models/sec", tx_per_sec)
        else:
            log.info(
                "  🐢 Slow: %.1f models/sec (consider --quick for testing)", tx_per_sec
            )

    overall_elapsed = time.perf_counter() - overall_start
    log.info("")
    log.info("Total wall time: %s", _fmt_duration(overall_elapsed))
    log.info("Done.")


def _update_provider_stats(
    results: dict,
    provider_id: str,
    *,
    skipped: bool = False,
    failed: bool = False,
    fitted: bool = False,
    n_points: int = 0,
    n_changepoints: int = 0,
    fit_time: float = 0.0,
):
    """Track per-provider training statistics."""
    if provider_id not in results:
        results[provider_id] = {
            "fitted": 0,
            "skipped": 0,
            "failed": 0,
            "total_points": 0,
            "total_changepoints": 0,
            "total_fit_time": 0.0,
        }
    s = results[provider_id]
    if skipped:
        s["skipped"] += 1
    if failed:
        s["failed"] += 1
    if fitted:
        s["fitted"] += 1
        s["total_points"] += n_points
        s["total_changepoints"] += n_changepoints
        s["total_fit_time"] += fit_time


def _log_provider_summary(results: dict):
    """Print per-provider training summary."""
    if not results:
        return

    log.info("")
    log.info("=" * 60)
    log.info("Per-Provider Training Summary")
    log.info("-" * 60)
    log.info(
        "  %-12s  %5s  %5s  %5s  %8s  %6s  %7s",
        "Provider",
        "Fit",
        "Skip",
        "Fail",
        "Avg Pts",
        "Avg CP",
        "Avg Time",
    )
    log.info("  " + "-" * 56)
    for pid in sorted(results.keys()):
        s = results[pid]
        avg_pts = s["total_points"] / max(s["fitted"], 1)
        avg_cp = s["total_changepoints"] / max(s["fitted"], 1)
        avg_t = s["total_fit_time"] / max(s["fitted"], 1)
        log.info(
            "  %-12s  %5d  %5d  %5d  %8.0f  %6.1f  %6.2fs",
            pid,
            s["fitted"],
            s["skipped"],
            s["failed"],
            avg_pts,
            avg_cp,
            avg_t,
        )
    log.info("=" * 60)


def _fmt_bytes(n: int) -> str:
    """Format byte count as human-readable string."""
    if n < 1024:
        return f"{n} B"
    elif n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    else:
        return f"{n / (1024 * 1024):.1f} MB"


# ===========================================================================
# Entry point
# ===========================================================================
if __name__ == "__main__":
    main()
