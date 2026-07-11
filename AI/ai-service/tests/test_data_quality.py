"""Tests for the data quality service + router."""

import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import app
from models.enums import ConfidenceEnum, FeedStatusEnum
from services import data_quality


# Use tempfile DB so FastAPI get_connection() sees the same data.
@pytest.fixture
def app_client(monkeypatch, tmp_path):
    db_path = str(tmp_path / "dq_test.db")
    boot = sqlite3.connect(db_path)
    boot.executescript("""
CREATE TABLE IF NOT EXISTS transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts));
CREATE TABLE IF NOT EXISTS provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts));
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    type TEXT, severity TEXT, ts TEXT);
""")
    boot.close()
    monkeypatch.setenv("AI_SERVICE_DB_PATH", db_path)
    return TestClient(app), db_path


@pytest.fixture
def seeded_db(monkeypatch, tmp_path):
    """sqlite3-level seeded DB — used for service-level tests that don't
    need to go through FastAPI."""
    db_path = str(tmp_path / "dq_svc.db")
    boot = sqlite3.connect(db_path)
    boot.executescript("""
CREATE TABLE IF NOT EXISTS transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts));
CREATE TABLE IF NOT EXISTS provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts));
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    type TEXT, severity TEXT, ts TEXT);
""")
    boot.close()
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_feeds(conn, provider_id, timestamps):
    conn.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        [(provider_id, ts.isoformat(sep=" ")) for ts in timestamps],
    )
    conn.commit()


def test_adaptive_threshold_for_fast_posting_provider(seeded_db):
    """Provider posts every 2 minutes -> stale threshold = 6 minutes
    (3 * median)."""
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(
        seeded_db, "bkash", [base + timedelta(minutes=2 * i) for i in range(50)]
    )
    status = data_quality.compute_provider_feed_status(
        "bkash",
        seeded_db,
        now=base + timedelta(minutes=99),
    )
    assert status["typical_interval_minutes"] == 2.0
    assert status["stale_threshold_minutes"] == 6.0


def test_adaptive_threshold_floor_at_5_minutes(seeded_db):
    """Provider with extremely tight posting (median 0.5 min) — still
    floor at STALE_THRESHOLD_MIN_FLOOR = 5 min."""
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(
        seeded_db, "bkash", [base + timedelta(seconds=30 * i) for i in range(50)]
    )
    status = data_quality.compute_provider_feed_status(
        "bkash",
        seeded_db,
        now=base + timedelta(seconds=30 * 50 + 60),  # 1 minute past last
    )
    # typical = 0.5 min, 3*typical = 1.5 min, floored at 5.0
    assert status["stale_threshold_minutes"] == 5.0


def test_status_unknown_when_no_updates(seeded_db):
    status = data_quality.compute_provider_feed_status(
        "bkash",
        seeded_db,
    )
    assert status["status"] == FeedStatusEnum.UNKNOWN.value


def test_status_stale_when_over_threshold(seeded_db):
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(
        seeded_db, "bkash", [base + timedelta(minutes=2 * i) for i in range(50)]
    )
    # Last update at base + 2*49 = base + 98 min. Set now to base + 110 min
    # so age = 12 min, well over the 6-min threshold.
    status = data_quality.compute_provider_feed_status(
        "bkash",
        seeded_db,
        now=base + timedelta(minutes=110),
    )
    assert status["status"] == FeedStatusEnum.STALE.value


def test_status_fresh_within_threshold(seeded_db):
    base = datetime(2026, 7, 11, 10, 0, 0)
    _seed_feeds(
        seeded_db, "bkash", [base + timedelta(minutes=2 * i) for i in range(50)]
    )
    # 1 minute past last update — under threshold
    status = data_quality.compute_provider_feed_status(
        "bkash",
        seeded_db,
        now=base + timedelta(minutes=99 + 1),
    )
    assert status["status"] == FeedStatusEnum.FRESH.value


def test_confidence_cap_unknown_when_any_unknown(seeded_db):
    statuses = {
        "bkash": "FRESH",
        "nagad": "UNKNOWN",
        "rocket": "FRESH",
        "cash": "FRESH",
    }
    assert (
        data_quality.compute_recommended_confidence_cap(statuses)
        == ConfidenceEnum.UNKNOWN
    )


def test_confidence_cap_low_when_any_stale(seeded_db):
    statuses = {
        "bkash": "FRESH",
        "nagad": "STALE",
        "rocket": "FRESH",
        "cash": "FRESH",
    }
    assert (
        data_quality.compute_recommended_confidence_cap(statuses) == ConfidenceEnum.LOW
    )


def test_confidence_cap_high_when_all_fresh(seeded_db):
    statuses = {
        "bkash": "FRESH",
        "nagad": "FRESH",
        "rocket": "FRESH",
        "cash": "FRESH",
    }
    assert (
        data_quality.compute_recommended_confidence_cap(statuses) == ConfidenceEnum.HIGH
    )


def test_feed_freshness_endpoint_returns_4_providers(app_client):
    client, db_path = app_client
    base = datetime(2026, 7, 11, 10, 0, 0)
    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        [
            ("bkash", (base + timedelta(minutes=2 * i)).isoformat(sep=" "))
            for i in range(50)
        ],
    )
    conn.commit()
    conn.close()
    r = client.get("/data-quality/feed-freshness")
    assert r.status_code == 200
    data = r.json()
    assert set(data["providers"].keys()) == {"bkash", "nagad", "rocket", "cash"}
    assert "recommended_confidence_cap" in data


def test_conflicts_endpoint_returns_empty_on_clean_alerts(app_client):
    client, _ = app_client
    r = client.get("/data-quality/conflicts")
    assert r.status_code == 200
    data = r.json()
    assert data["conflicts"] == []
