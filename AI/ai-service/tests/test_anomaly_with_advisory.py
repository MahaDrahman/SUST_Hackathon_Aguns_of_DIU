"""End-to-end tests: /anomalies responses carry the advisory block."""

import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import app
from data_access.connection import SCHEMA


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    db_path = str(tmp_path / "advisory_test.db")
    boot = sqlite3.connect(db_path)
    boot.executescript(SCHEMA)
    boot.close()
    monkeypatch.setenv("AI_SERVICE_DB_PATH", db_path)
    return TestClient(app), db_path


def _seed_burst(conn):
    """Seed a velocity burst on bkash AG-014 → VELOCITY_SPIKE fires.

    Baseline uses UTC dates so it lands inside SQLite's
    ``datetime('now', '-7 days')`` window regardless of when the test
    runs; the burst tail is at ~now-1 minute so the FastAPI handler's
    ``datetime.now(timezone.utc)``-driven trailing 10-min window sees
    it.
    """
    from datetime import timezone

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    base = now - timedelta(days=5)
    conn.executemany(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash", now.isoformat(sep=" "), 8000.0),
            ("AG-014", "nagad", now.isoformat(sep=" "), 95000.0),
            ("AG-014", "rocket", now.isoformat(sep=" "), 47000.0),
            ("AG-014", "cash", now.isoformat(sep=" "), 50000.0),
        ],
    )
    # Baseline: same hour-of-day as now, 5 prior days, varied per-minute.
    counts_per_minute = [0, 2, 0, 1, 3, 0, 2, 1, 0, 4, 1, 0, 2, 0, 1]
    tx_id = 0
    for d in range(5):
        day_base = base.replace(minute=0, second=0, microsecond=0) + timedelta(days=d)
        for m, count in enumerate(counts_per_minute):
            for k in range(count):
                conn.execute(
                    "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
                    "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        f"T-base-{tx_id}",
                        "AG-014",
                        "bkash",
                        (day_base + timedelta(minutes=m)).isoformat(sep=" "),
                        "cash_out",
                        200.0,
                        f"H-{tx_id}",
                        "success",
                    ),
                )
                tx_id += 1
    # Burst: 120 txs over ~3 min, ending ~2 min ago so trailing
    # 10-min window captures them.
    burst_start = now - timedelta(minutes=4)
    for i in range(120):
        conn.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, "
            "amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-burst-{i}",
                "AG-014",
                "bkash",
                (burst_start + timedelta(seconds=i * 1)).isoformat(sep=" "),
                "cash_out",
                5000.0,
                f"H-burst-{i}",
                "success",
            ),
        )
    conn.commit()


def test_anomaly_response_carries_advisory_block(app_client):
    client, db_path = app_client
    _seed_burst(sqlite3.connect(db_path))
    r = client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200, r.text
    data = r.json()
    fired = [a for a in data["anomalies"] if a["type"] == "VELOCITY_SPIKE"]
    assert len(fired) >= 1
    a = fired[0]
    assert "advisory" in a, "Anomaly missing advisory block"
    assert a["advisory"]["narrative"]["en"]
    assert a["advisory"]["narrative"]["bn"]
    assert a["advisory"]["followup"]["action"]
    assert a["advisory"]["followup"]["label"]["en"]
    assert a["advisory"]["followup"]["instructions"]["en"]
    assert a["advisory"]["followup"]["instructions"]["bn"]


def test_anomaly_advisory_action_uses_safe_workflow_verbs(app_client):
    client, db_path = app_client
    _seed_burst(sqlite3.connect(db_path))
    r = client.get("/anomalies/AG-014/bkash")
    data = r.json()
    if data["anomalies"]:
        a = data["anomalies"][0]
        # Action verb should be one of the safe followup actions.
        assert a["advisory"]["followup"]["action"] in {
            "no_action",
            "monitor_only",
            "verify_with_agent",
            "request_field_officer",
            "request_topup",
            "hold_for_audit",
            "escalate_provider_ops",
            "escalate_area_manager",
            "escalate_fraud_team",
        }


def test_anomaly_response_per_provider_carries_advisory(app_client):
    client, db_path = app_client
    _seed_burst(sqlite3.connect(db_path))
    r = client.get("/anomalies/AG-014/bkash")
    for a in r.json()["anomalies"]:
        assert "advisory" in a


def test_no_anomaly_no_advisory(app_client):
    """When /anomalies returns zero anomalies, the response stays
    valid (no spurious advisor keys)."""
    client, _ = app_client
    r = client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200
    assert r.json()["anomalies"] == []


def test_advisory_narrative_has_substituted_vars(app_client):
    """Concrete values should be substituted into the narrative."""
    client, db_path = app_client
    _seed_burst(sqlite3.connect(db_path))
    r = client.get("/anomalies/AG-014/bkash")
    data = r.json()
    for a in data["anomalies"]:
        if a["type"] == "VELOCITY_SPIKE":
            en = a["advisory"]["narrative"]["en"]
            bn = a["advisory"]["narrative"]["bn"]
            # Some concrete value substituted in (not literal $vars).
            assert "$count" not in en
            assert "$window" not in en
            assert "$" not in en or any(c.isdigit() for c in en)
            # Same expectation on the Bangla copy.
            assert "$count" not in bn
            assert "$window" not in bn
            assert "$" not in bn or any(c.isdigit() for c in bn)
