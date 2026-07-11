"""End-to-end tests for the /narrate endpoint."""

from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def test_narrate_forecast_warning_provider():
    r = client.post(
        "/narrate",
        json={
            "template_key": "forecast_warning_provider",
            "vars": {"provider_name": "bKash", "eta_time": "5:20 PM"},
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert "bKash" in data["en"]
    assert "bKash" in data["bn"]


def test_narrate_anomaly_structuring_template_present():
    r = client.post(
        "/narrate",
        json={
            "template_key": "anomaly_structuring",
            "vars": {"count": 5, "total": 30000, "window": 15},
        },
    )
    assert r.status_code == 200
    assert "5" in r.json()["en"]


def test_narrate_anomaly_failure_rate_template_present():
    r = client.post(
        "/narrate",
        json={
            "template_key": "anomaly_failure_rate",
            "vars": {"ratio": 4.2, "window": 15},
        },
    )
    assert r.status_code == 200
    assert "4.2" in r.json()["en"]


def test_narrate_anomaly_composite_template_present():
    r = client.post(
        "/narrate",
        json={"template_key": "anomaly_composite", "vars": {}},
    )
    assert r.status_code == 200


def test_narrate_routing_provider_ops_template_present():
    r = client.post(
        "/narrate",
        json={"template_key": "routing_provider_ops", "vars": {}},
    )
    assert r.status_code == 200


def test_narrate_missing_template_key_returns_400():
    r = client.post("/narrate", json={"template_key": "", "vars": {}})
    assert r.status_code == 400


def test_narrate_unknown_template_returns_empty_strings():
    r = client.post(
        "/narrate",
        json={"template_key": "does_not_exist", "vars": {}},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["en"] == ""
    assert data["bn"] == ""


def test_narrate_data_quality_stale_template_present():
    r = client.post(
        "/narrate",
        json={
            "template_key": "data_quality_stale",
            "vars": {"provider_name": "Nagad"},
        },
    )
    assert r.status_code == 200
    assert "Nagad" in r.json()["en"]
