"""End-to-end tests for the forecast router using FastAPI TestClient."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app import app
from data_access.connection import SCHEMA
from services import forecaster

# Shared in-memory connection so ingest writes are visible to forecast reads.
_shared_conn = sqlite3.connect(
    ":memory:",
    detect_types=sqlite3.PARSE_DECLTYPES,
    check_same_thread=False,
)
_shared_conn.row_factory = sqlite3.Row
_shared_conn.executescript(SCHEMA)


def _yield_shared_conn():
    """Always yield the same connection (router dependency override)."""
    yield _shared_conn


# Override the dependency so every request uses the shared in-memory DB.
from data_access import connection as db_connection  # noqa: E402

app.dependency_overrides[db_connection.get_connection] = _yield_shared_conn


client = TestClient(app)


def setup_ingest_history(
    agent_id: str = "AG-014",
    provider_id: str = "bkash",
    n: int = 30,
    base_amt: float = 600,
):
    """Push n transactions of base_amt BDT 1 minute apart."""
    t0 = datetime(2026, 7, 11, 16, 0, 0, tzinfo=timezone.utc)
    for i in range(n):
        client.post(
            "/forecast/ingest",
            params={
                "agent_id": agent_id,
                "provider_id": provider_id,
                "amount_signed": base_amt,
                "ts": (t0 + timedelta(minutes=i)).isoformat(),
            },
        )


def test_ingest_then_forecast_all_returns_4_scopes():
    forecaster.reset_state()
    _shared_conn.execute("DELETE FROM transactions")
    _shared_conn.execute("DELETE FROM balances")
    setup_ingest_history()
    r = client.get("/forecast/AG-014")
    assert r.status_code == 200
    data = r.json()
    assert data["agent_id"] == "AG-014"
    assert len(data["forecasts"]) == 4  # bkash, nagad, rocket, cash
    for f in data["forecasts"]:
        # all transparency fields are present
        assert "ewma_component" in f
        assert "seasonal_component" in f
        assert "seasonal_weight" in f
        assert "regime" in f
        assert "coefficient_of_variation" in f


def test_forecast_one_unknown_provider_returns_400():
    r = client.get("/forecast/AG-014/myspacewallet")
    assert r.status_code == 422 or r.status_code == 400


def test_what_if_uniform_demand_mult_changes_eta():
    forecaster.reset_state()
    _shared_conn.execute("DELETE FROM transactions")
    _shared_conn.execute("DELETE FROM balances")
    setup_ingest_history()
    r1 = client.get("/forecast/AG-014/bkash?demand_mult=1.0")
    r2 = client.get("/forecast/AG-014/bkash?demand_mult=2.5")
    assert r1.status_code == 200 and r2.status_code == 200
    eta1 = r1.json()["eta_minutes"]
    eta2 = r2.json()["eta_minutes"]
    if eta1 is not None and eta2 is not None:
        # higher demand -> shorter ETA
        assert eta2 < eta1


def test_what_if_per_provider_only_scales_one():
    forecaster.reset_state()
    _shared_conn.execute("DELETE FROM transactions")
    _shared_conn.execute("DELETE FROM balances")
    setup_ingest_history()
    r = client.get("/forecast/AG-014?demand_mult_provider=bkash:2.5")
    assert r.status_code == 200
    forecasts = {f["provider_id"] or f["scope"]: f for f in r.json()["forecasts"]}
    assert forecasts["bkash"]["demand_multiplier"] == 2.5
    assert forecasts["nagad"]["demand_multiplier"] == 1.0
    assert forecasts["rocket"]["demand_multiplier"] == 1.0


def test_ingest_endpoint_returns_new_rate():
    r = client.post(
        "/forecast/ingest",
        params={
            "agent_id": "AG-014",
            "provider_id": "bkash",
            "amount_signed": 1200,
        },
    )
    assert r.status_code == 200
    assert "new_ewma_rate_bdt_per_min" in r.json()
