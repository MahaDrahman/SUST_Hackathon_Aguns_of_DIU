"""Tests for the metrics endpoints.

These tests assert the SHAPE of responses (schemas validate) and the
loading priority (cached > on-demand). The actual numerical correctness
is verified by metrics/eval.py (chunk 14) writing the cached files.
"""

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    """Use tempfile DB so forecaster.reset_state etc. doesn't leak."""
    db_path = str(tmp_path / "metrics_test.db")
    boot = sqlite3.connect(db_path)
    boot.executescript("""
CREATE TABLE IF NOT EXISTS transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT, status TEXT,
    sender_id TEXT, receiver_id TEXT, zone_id TEXT, customer_id TEXT);
CREATE TABLE IF NOT EXISTS balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts));
""")
    boot.close()
    monkeypatch.setenv("AI_SERVICE_DB_PATH", db_path)
    return TestClient(app)


def test_lead_time_returns_schema(app_client):
    r = app_client.get("/metrics/lead-time")
    assert r.status_code == 200
    data = r.json()
    assert "mean_minutes" in data
    assert "p50_minutes" in data
    assert "p90_minutes" in data
    assert "n_shortage_events" in data


def test_precision_at_k_returns_schema(app_client):
    r = app_client.get("/metrics/precision-at-k?k=5")
    assert r.status_code == 200
    data = r.json()
    assert data["k"] == 5
    assert "combined_precision_at_k" in data
    assert "per_detector" in data


def test_calibration_returns_schema(app_client):
    r = app_client.get("/metrics/calibration")
    assert r.status_code == 200
    data = r.json()
    assert "buckets" in data
    assert "notes" in data


def test_ablation_returns_three_rows(app_client):
    r = app_client.get("/metrics/ablation")
    assert r.status_code == 200
    data = r.json()
    assert len(data["rows"]) == 3
    names = {row["model_name"] for row in data["rows"]}
    assert names == {"naive_tumbling_mean", "ewma_only", "full_model"}


def test_latency_returns_schema(app_client):
    r = app_client.get("/metrics/latency?n_agents=2&tx_per_agent=10")
    assert r.status_code == 200
    data = r.json()
    assert "forecast_p50_ms" in data
    assert "forecast_p95_ms" in data


def test_metrics_endpoints_listed_in_openapi(app_client):
    r = app_client.get("/openapi.json")
    paths = r.json()["paths"]
    assert "/metrics/lead-time" in paths
    assert "/metrics/precision-at-k" in paths
    assert "/metrics/calibration" in paths
    assert "/metrics/ablation" in paths
    assert "/metrics/latency" in paths


def test_cached_file_overrides_on_demand(app_client, tmp_path, monkeypatch):
    """Drop a JSON cache and verify the endpoint serves it."""
    # The metrics router loads from its RESULTS_DIR relative to the
    # metrics package; override by writing a JSON file at the standard
    # path. We can't easily redirect RESULTS_DIR without code edits, so
    # we write into the actual results dir and clean up.
    from metrics.routers import metrics as metrics_module

    target = metrics_module.RESULTS_DIR / "lead_time.json"
    payload = {
        "mean_minutes": 12.5,
        "p50_minutes": 10.0,
        "p90_minutes": 25.0,
        "n_shortage_events": 7,
    }
    target.write_text(json.dumps(payload), encoding="utf-8")
    try:
        r = app_client.get("/metrics/lead-time")
        assert r.status_code == 200
        data = r.json()
        assert data["mean_minutes"] == 12.5
        assert data["n_shortage_events"] == 7
    finally:
        if target.exists():
            target.unlink()
