"""Tests for request_id propagation, health, and JSON logs.

These cover chunk 15 — observability middleware, JSON logging,
hardened /health endpoint.
"""
from __future__ import annotations

import json
import logging
import os

import pytest
from fastapi.testclient import TestClient

from app import app


@pytest.fixture
def client():
    return TestClient(app)


def test_health_includes_db_status(client):
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert "status" in data
    assert data["db_reachable"] is True
    assert isinstance(data["known_providers"], list)
    assert len(data["known_providers"]) == 4


def test_response_carries_request_id_header(client):
    r = client.get("/health")
    headers_lower = {k.lower() for k in r.headers.keys()}
    assert "x-request-id" in headers_lower
    rid = r.headers.get("x-request-id")
    # Auto-generated UUIDs are 36 chars long
    assert rid and len(rid) >= 8


def test_supplied_request_id_is_echoed_back(client):
    r = client.get("/health", headers={"x-request-id": "test-rid-001"})
    assert r.headers.get("x-request-id") == "test-rid-001"


def test_request_appears_in_access_log(client, caplog):
    caplog.set_level(logging.INFO)
    r = client.get("/health")
    assert r.status_code == 200
    found = any("request_completed" in rec.message for rec in caplog.records)
    assert found, "Expected request_completed access-log entry"


def test_log_emits_valid_json(client, caplog):
    """Captured log records should carry our extra fields as JSON-serializable
    keys. We don't capture stdout here, but we do construct the formatter
    directly and feed it a fake record."""
    from services.logging_config import JsonFormatter

    fmt = JsonFormatter()
    record = logging.LogRecord(
        name="ai-service.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=10,
        msg="hello world",
        args=(),
        exc_info=None,
    )
    record.request_id = "abc-123"
    record.method = "GET"
    record.path = "/health"
    record.status_code = 200
    record.duration_ms = 12.3

    line = fmt.format(record)
    parsed = json.loads(line)
    assert parsed["request_id"] == "abc-123"
    assert parsed["method"] == "GET"
    assert parsed["status_code"] == 200
    assert parsed["duration_ms"] == 12.3
    assert parsed["message"] == "hello world"
    assert parsed["level"] == "INFO"


def test_db_health_returns_false_when_db_path_invalid(client, monkeypatch):
    """If the DB path is broken, /health surfaces it as db_reachable=False
    while keeping status="ok" (LB should still route)."""
    monkeypatch.setenv("AI_SERVICE_DB_PATH", "/nonexistent/path/to/db.sqlite")
    r = client.get("/health")
    data = r.json()
    # /health still returns 200 (LB should still route to us)
    assert r.status_code == 200
    assert data["db_reachable"] is False
    assert data["status"] == "ok"