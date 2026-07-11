"""Smoke-test fixtures.

We use a temporary SQLite file (not ``:memory:``) because the FastAPI
app opens its own connection per request, and two ``:memory:``
connections are different databases. A shared file means both the
test's seed fixtures and the app's request handlers see the same data.
"""

from __future__ import annotations

import os
import sqlite3

import pytest


@pytest.fixture
def db_path(tmp_path):
    """Yield a unique path for a fresh DB per test."""
    p = tmp_path / "smoke.sqlite"
    # Initialise the schema
    SCHEMA = """
    CREATE TABLE transactions (
        tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
        ts TEXT, type TEXT, amount REAL, account_hash TEXT,
        status TEXT DEFAULT 'success',
        sender_id TEXT, receiver_id TEXT, zone_id TEXT, customer_id TEXT,
        device_hash TEXT
    );
    CREATE TABLE balances (
        agent_id TEXT, provider_id TEXT, ts TEXT,
        current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
    );
    CREATE TABLE provider_feeds (
        provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
    );
    CREATE TABLE alerts (
        alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
        type TEXT, severity TEXT, ts TEXT
    );
    CREATE TABLE behavioral_features (
        agent_id TEXT, provider_id TEXT, as_of_date TEXT,
        mean_amount REAL, std_amount REAL, mean_hour REAL, std_hour REAL,
        weekday_mix TEXT, counterparty_concentration REAL,
        sample_size INTEGER, computed_at TEXT,
        PRIMARY KEY (agent_id, provider_id, as_of_date)
    );
    CREATE TABLE regime_log (
        agent_id TEXT, provider_id TEXT, regime TEXT, computed_at TEXT,
        PRIMARY KEY (agent_id, provider_id, computed_at)
    );
    CREATE TABLE anomaly_outcomes (
        anomaly_id TEXT PRIMARY KEY,
        outcome TEXT, decided_by TEXT, decided_at TEXT,
        agent_id TEXT, provider_id TEXT, ai_type TEXT,
        ai_score REAL, ai_version TEXT
    );
    CREATE TABLE active_thresholds (
        detector_name TEXT PRIMARY KEY,
        multiplier REAL, sample_size INTEGER, computed_at TEXT
    );
    """
    conn = sqlite3.connect(str(p))
    conn.executescript(SCHEMA)
    conn.close()
    # Point the FastAPI app at the same file
    os.environ["AI_SERVICE_DB_PATH"] = str(p)
    yield str(p)


@pytest.fixture
def db_conn(db_path):
    """Yield a connection to the same DB the app will use."""
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


@pytest.fixture
def app_client(db_path):
    from fastapi.testclient import TestClient
    from app import app

    # Other test modules (e.g. test_forecast_router.py) override the
    # `get_connection` dependency to point at a shared in-memory DB.
    # For the smoke tests we want the FastAPI app to read from the
    # per-test SQLite file set up in ``db_path``. Clear any leftover
    # dependency overrides before constructing the client.
    app.dependency_overrides.clear()
    return TestClient(app)
