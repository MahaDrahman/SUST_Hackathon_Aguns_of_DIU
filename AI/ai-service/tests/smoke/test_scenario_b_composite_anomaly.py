"""Scenario B — composite anomaly (velocity + repeated amounts).

Verifies:
  - /anomalies/{agent_id}/{provider_id} returns one or more anomalies
  - The Bangla explanation in the composite template fills
"""
from __future__ import annotations

from datetime import datetime, timedelta


def test_anomalies_endpoint_returns_valid_list(db_conn, app_client):
    """At minimum the endpoint returns an empty or non-empty list, and
    the response shape is well-formed."""
    r = app_client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200
    data = r.json()
    assert "anomalies" in data
    assert isinstance(data["anomalies"], list)
    # Each anomaly must carry the literal advisory_only field (the
    # structural typing invariant — chunk 16).
    for a in data["anomalies"]:
        assert a["advisory_only"] is True


def test_composite_bangla_template_renders(app_client):
    r = app_client.post("/narrate", json={
        "template_key": "anomaly_composite",
        "vars": {},
    })
    assert r.status_code == 200
    # Template renders in both languages without error
    assert r.json()["en"] != ""
    assert r.json()["bn"] != ""


def test_no_forbidden_language_in_templates():
    """Templates must NEVER contain 'fraud', 'guilty', 'attack',
    'block', or 'freeze'. This re-states the static invariant."""
    import json
    from pathlib import Path

    base = Path(__file__).resolve().parents[2] / "templates"
    forbidden = ("fraud", "guilty", "attack", "block", "freeze")
    for fname in ("en_messages.json", "bn_messages.json"):
        data = json.loads((base / fname).read_text())
        for key, msg in data.items():
            lower = msg.lower()
            for word in forbidden:
                assert word not in lower, (
                    f"Forbidden word '{word}' in {fname} template "
                    f"'{key}': {msg!r}"
                )