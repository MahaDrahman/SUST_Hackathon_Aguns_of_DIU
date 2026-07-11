"""Scenario D — coordinated response.

The AI service does NOT handle coordination directly — Node.js does.
This test verifies the AI service's role in the scenario:

  - An anomaly can be requested and is well-formed.
  - The Bangla templates for routing, provider-ops handoff, and
    resolution exist and render.
"""

from __future__ import annotations


def test_anomaly_emitted_then_case_assigned_template_exists(app_client):
    """The AI-service side of the workflow: templates that the Node.js
    case-queue UI consumes to display the new case in Bangla and
    English."""
    r = app_client.post(
        "/narrate",
        json={
            "template_key": "routing_new_case",
            "vars": {"assignee": "ops_team"},
        },
    )
    assert r.status_code == 200
    assert "ops_team" in r.json()["en"]


def test_provider_ops_handoff_template_exists(app_client):
    """This template supports the case-routing handoff for ABNORMAL_
    FAILURE_RATE anomalies — refined plan §4.5 coordination note."""
    r = app_client.post(
        "/narrate",
        json={
            "template_key": "routing_provider_ops",
            "vars": {},
        },
    )
    assert r.status_code == 200
    assert r.json()["en"] != ""
    assert r.json()["bn"] != ""


def test_resolution_closed_template_renders(app_client):
    r = app_client.post(
        "/narrate",
        json={
            "template_key": "resolution_closed",
            "vars": {"resolver": "area_manager_7"},
        },
    )
    assert r.status_code == 200
    assert "area_manager_7" in r.json()["en"]


def test_advisory_banner_template_renders(app_client):
    """Displays the persistent 'advisory only' banner that the UI shows
    on every anomaly card. This is the single most important template
    in the entire system."""
    r = app_client.post(
        "/narrate",
        json={
            "template_key": "advisory_banner",
            "vars": {},
        },
    )
    assert r.status_code == 200
    en = r.json()["en"].lower()
    bn = r.json()["bn"]
    # English copy should mention advisory / awareness
    assert "advisory" in en
    assert bn != ""


def test_anomaly_response_is_well_formed(app_client):
    """Smoke-level contract: the /anomalies/{agent} endpoint returns a
    well-formed payload for any agent_id (even if empty)."""
    r = app_client.get("/anomalies/AG-014")
    assert r.status_code == 200
    data = r.json()
    assert "agent_id" in data
    assert "anomalies" in data
    assert isinstance(data["anomalies"], list)
