"""End-to-end tests for the anomaly router."""

import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import app
from data_access.connection import SCHEMA


# Use a per-test tempfile DB so the FastAPI get_connection() (which
# reads AI_SERVICE_DB_PATH at request time) sees the seeded data.
@pytest.fixture
def app_client(monkeypatch, tmp_path):
    db_path = str(tmp_path / "router_test.db")
    # Pre-create with schema
    boot = sqlite3.connect(db_path)
    boot.executescript(SCHEMA)
    boot.close()
    monkeypatch.setenv("AI_SERVICE_DB_PATH", db_path)
    return TestClient(app), db_path


def _seed(conn, n_baseline, n_burst, status="success"):
    """Lay down `n_baseline` quiet txs and `n_burst` burst txs on bkash
    AG-014 over the trailing week. Adds balances too."""
    conn.executemany(
        "INSERT INTO balances VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash", "2026-07-11T16:00:00", 8000.0),
            ("AG-014", "nagad", "2026-07-11T16:00:00", 95000.0),
            ("AG-014", "rocket", "2026-07-11T16:00:00", 47000.0),
            ("AG-014", "cash", "2026-07-11T16:00:00", 50000.0),
        ],
    )
    base = datetime(2026, 7, 4, 16, 0, 0)
    for d in range(7):
        for m in range(n_baseline // 7):
            conn.execute(
                "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"T-base-{d}-{m}",
                    "AG-014",
                    "bkash",
                    (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                    "cash_out",
                    200.0,
                    f"H-{d}-{m}",
                    status,
                ),
            )
    burst_t = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(n_burst):
        conn.execute(
            "INSERT INTO transactions(tx_id, agent_id, provider_id, ts, type, amount, account_hash, status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                f"T-burst-{i}",
                "AG-014",
                "bkash",
                (burst_t - timedelta(minutes=5) + timedelta(seconds=i * 5)).isoformat(
                    sep=" "
                ),
                "cash_out",
                5000.0,
                f"H-burst-{i}",
                status,
            ),
        )
    conn.commit()


def test_anomalies_for_agent_returns_typed_response(app_client):
    client, db_path = app_client
    _seed(sqlite3.connect(db_path), n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["agent_id"] == "AG-014"
    for a in data["anomalies"]:
        assert a["advisory_only"] is True
        assert a["agent_id"] == "AG-014"
        assert a["anomaly_id"].startswith("ANM-")
        assert a["type"] in {
            "VELOCITY_SPIKE",
            "REPEATED_AMOUNT",
            "BALANCE_CONFLICT",
            "CIRCULAR_ACTIVITY",
            "IMPLAUSIBLE_TRAVEL",
            "ABNORMAL_FAILURE_RATE",
            "FAN_IN_PATTERN",
            "RATIO_DRIFT",
            "COUNTERPARTY_CONCENTRATION",
            "BEHAVIORAL_DISTANCE",
            "MULTI_ACCOUNT_LINKAGE",
            "GRAPH_COMMUNITY",
            "POST_FLAG_CHURN",
        }


def test_anomalies_single_provider_scope(app_client):
    client, db_path = app_client
    _seed(sqlite3.connect(db_path), n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200, r.text
    for a in r.json()["anomalies"]:
        assert a["provider_id"] == "bkash"


def test_unknown_provider_returns_400(app_client):
    client, _ = app_client
    r = client.get("/anomalies/AG-014/myspacewallet")
    assert r.status_code in (400, 422)


def test_anomalies_batch_returns_dict_keyed_by_agent(app_client):
    client, _ = app_client
    body = {"agent_ids": ["AG-014", "AG-999"]}
    r = client.post("/anomalies/batch", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "AG-014" in data["results"]
    assert "AG-999" in data["results"]


def test_anomalies_batch_empty_list_is_400(app_client):
    client, _ = app_client
    r = client.post("/anomalies/batch", json={"agent_ids": []})
    assert r.status_code == 400


def test_composite_signal_present_when_2plus_distinct_fire(app_client):
    """Hard scenario: velocity spike + repeated amounts together ->
    both anomalies carry composite_signal."""
    client, db_path = app_client
    _seed(sqlite3.connect(db_path), n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200, r.text
    data = r.json()
    distinct_types_fired = {a["type"] for a in data["anomalies"]}
    if {"VELOCITY_SPIKE", "REPEATED_AMOUNT"}.issubset(distinct_types_fired):
        for a in data["anomalies"]:
            assert a.get("composite_signal") is not None
            assert "VELOCITY_SPIKE" in a["composite_signal"]["co_occurring_types"]
            assert "REPEATED_AMOUNT" in a["composite_signal"]["co_occurring_types"]


def test_response_includes_all_11_type_keys_in_openapi(app_client):
    """Even before all detectors fire, OpenAPI advertises the union."""
    client, _ = app_client
    r = client.get("/openapi.json")
    schema = r.json()
    # Pydantic v2 emits Anomaly.type as a $ref to AnomalyTypeEnum (not an
    # inline enum), so we resolve the ref.
    anomaly_def = schema["components"]["schemas"]["Anomaly"]
    type_ref = anomaly_def["properties"]["type"]
    if "$ref" in type_ref:
        ref_name = type_ref["$ref"].rsplit("/", 1)[-1]
        type_enum = schema["components"]["schemas"][ref_name]["enum"]
    else:
        type_enum = type_ref["enum"]
    assert set(type_enum) == {
        "VELOCITY_SPIKE",
        "REPEATED_AMOUNT",
        "CIRCULAR_ACTIVITY",
        "BALANCE_CONFLICT",
        "IMPLAUSIBLE_TRAVEL",
        "ABNORMAL_FAILURE_RATE",
        "FAN_IN_PATTERN",
        "RATIO_DRIFT",
        "COUNTERPARTY_CONCENTRATION",
        "BEHAVIORAL_DISTANCE",
        "MULTI_ACCOUNT_LINKAGE",
        "GRAPH_COMMUNITY",
        "POST_FLAG_CHURN",
    }
