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
    status         TEXT NOT NULL DEFAULT 'success',
    -- Phase 4 additions: optional columns used by Patterns 4 (circular),
    -- 6 (location/time), 8 (fan-in), and 10 (cross-provider). Older
    -- databases will have these added via ALTER TABLE in `create_db()`.
    sender_id      TEXT,
    receiver_id    TEXT,
    zone_id        TEXT,
    customer_id    TEXT,
    -- Phase 5: device fingerprint. Nullable; populate via
    -- sha256(account_hash + '|device_v1') in the sync layer when missing.
    -- Used by Pattern 13 (MULTI_ACCOUNT_LINKAGE) to upgrade linkage
    -- evidence from Jaccard+co-activity to exact device match.
    device_hash    TEXT
);
CREATE INDEX IF NOT EXISTS ix_tx_agent_provider_ts
    ON transactions(agent_id, provider_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_sender_receiver
    ON transactions(sender_id, receiver_id);
CREATE INDEX IF NOT EXISTS ix_tx_customer_ts
    ON transactions(customer_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_zone_ts
    ON transactions(zone_id, ts);
CREATE INDEX IF NOT EXISTS ix_tx_device_hash
    ON transactions(device_hash) WHERE device_hash IS NOT NULL;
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
CREATE TABLE IF NOT EXISTS behavioral_features (
    -- Per (agent, provider) rolling feature cache used by the
    -- BEHAVIORAL_DISTANCE detector (Pattern 11 in the redesigned set).
    -- Refreshed on demand from the trailing 30 days of transactions;
    -- the cache is the baseline against which the last 24h of activity
    -- is scored. Cold-start fallback (sample_size < 30) substitutes
    -- cross-agent population statistics from the live transactions.
    agent_id                       TEXT NOT NULL,
    provider_id                    TEXT NOT NULL,
    as_of_date                     TEXT NOT NULL,
    mean_amount                    REAL NOT NULL,
    std_amount                     REAL NOT NULL,
    mean_hour                      REAL NOT NULL,
    std_hour                       REAL NOT NULL,
    weekday_mix                    TEXT NOT NULL,   -- JSON: {0..6: float}
    counterparty_concentration    REAL NOT NULL,    -- 0.0-1.0 Gini-ish
    sample_size                    INTEGER NOT NULL,
    computed_at                    TEXT NOT NULL,
    PRIMARY KEY (agent_id, provider_id, as_of_date)
);
CREATE INDEX IF NOT EXISTS ix_behavioral_agent_provider
    ON behavioral_features(agent_id, provider_id);
CREATE TABLE IF NOT EXISTS regime_log (
    -- Phase-6: appended every time compute_regime() runs. Used by
    -- detectors 1 (velocity) and 2 (repeated amounts) to widen
    -- thresholds under VOLATILE. The detector-side default remains
    -- NORMAL when the log is empty.
    agent_id    TEXT NOT NULL,
    provider_id TEXT NOT NULL,
    regime      TEXT NOT NULL,
    computed_at TEXT NOT NULL,
    PRIMARY KEY (agent_id, provider_id, computed_at)
);
CREATE INDEX IF NOT EXISTS ix_regime_log_agent_provider
    ON regime_log(agent_id, provider_id);
CREATE TABLE IF NOT EXISTS anomaly_outcomes (
    -- Phase-7 (adaptive thresholds): one row per resolved AI anomaly.
    -- Populated by routers/outcomes.py (POST /outcomes) when the
    -- backend forwards an analyst's confirmed/false_positive/inconclusive
    -- decision. Read by services/calibration.py to recompute per-detector
    -- threshold multipliers. PRIMARY KEY on anomaly_id is the natural
    -- key — the same anomaly may be resolved multiple times; only the
    -- most recent outcome is retained.
    anomaly_id   TEXT PRIMARY KEY,
    outcome      TEXT NOT NULL CHECK(outcome IN
                  ('confirmed', 'false_positive', 'inconclusive')),
    decided_by   TEXT,
    decided_at   TEXT NOT NULL,
    agent_id     TEXT,
    provider_id  TEXT,
    ai_type      TEXT,
    ai_score     REAL,
    ai_version   TEXT
);
CREATE INDEX IF NOT EXISTS ix_outcomes_ai_type
    ON anomaly_outcomes(ai_type, outcome);
CREATE INDEX IF NOT EXISTS ix_outcomes_decided_at
    ON anomaly_outcomes(decided_at);
CREATE TABLE IF NOT EXISTS active_thresholds (
    -- Phase-7 (adaptive thresholds): one row per detector carrying the
    -- current multiplier (1.0 = baseline; >1.0 = tighter; <1.0 = looser).
    -- The in-memory cache in services/anomaly.py reads this on a 5-min
    -- TTL. Multipliers are clamped to [0.5, 2.0] when written.
    detector_name TEXT PRIMARY KEY,
    multiplier    REAL NOT NULL,
    sample_size   INTEGER NOT NULL,
    computed_at   TEXT NOT NULL
);
"""


def get_db_path() -> str:
    return os.environ.get(DB_PATH_ENV, DEFAULT_DB_PATH)


def create_db(db_path: str) -> None:
    """Create a fresh SQLite database with the MFS schema.

    Also performs an additive migration: if `transactions` already
    exists without the phase-4 columns (``sender_id``, ``receiver_id``,
    ``zone_id``, ``customer_id``), add them. New detectors simply
    return empty findings on rows where the column is NULL.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    # Phase-4 additive migration — safe to run on legacy DBs.
    for col_ddl in (
        "ALTER TABLE transactions ADD COLUMN sender_id TEXT",
        "ALTER TABLE transactions ADD COLUMN receiver_id TEXT",
        "ALTER TABLE transactions ADD COLUMN zone_id TEXT",
        "ALTER TABLE transactions ADD COLUMN customer_id TEXT",
        # Phase-5: device_hash for multi-accounting detection.
        "ALTER TABLE transactions ADD COLUMN device_hash TEXT",
    ):
        try:
            conn.execute(col_ddl)
        except sqlite3.OperationalError:
            # Column already exists — migration is idempotent.
            pass
    conn.commit()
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

    ``check_same_thread=False`` because FastAPI dispatches sync route
    handlers on a threadpool; the connection may be opened in one
    thread and the route body executed in another. SQLite serialises
    access internally so this is safe for our read-mostly workload
    (and writes are wrapped in explicit ``with conn:`` transactions
    by the repository helpers).
    """
    resolved = get_db_path()
    conn = sqlite3.connect(
        resolved,
        detect_types=sqlite3.PARSE_DECLTYPES,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
