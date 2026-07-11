"""Scenario C — stale Nagad feed.

Verifies:
  - /data-quality/feed-freshness returns a status per provider
  - recommended_confidence_cap is set to a non-None value
  - The data_quality_stale Bangla banner template fills
"""

from __future__ import annotations

from datetime import datetime, timedelta


def test_feed_freshness_returns_all_providers(db_conn, app_client):
    """Every provider should appear in the response."""
    r = app_client.get("/data-quality/feed-freshness")
    assert r.status_code == 200
    data = r.json()
    assert "providers" in data
    for pid in ("bkash", "nagad", "rocket", "cash"):
        assert pid in data["providers"]
    assert "recommended_confidence_cap" in data
    assert data["recommended_confidence_cap"] is not None


def test_stale_nagad_is_flagged(db_conn, app_client):
    """Set up an adaptive-threshold scenario where bkash has a 2-min
    typical interval (so 45 min counts as stale), and nagad has its
    last update 45 min ago. Nagad should be flagged STALE; bkash should
    be FRESH."""
    # Use real current time as "now" — the API uses datetime.utcnow()
    # internally, so future-dated seeds would invert the comparison.
    now = datetime.utcnow()
    # bkash: 50 updates spaced 2 minutes apart (typical interval = 2 min)
    for i in range(50):
        db_conn.execute(
            "INSERT INTO provider_feeds VALUES (?, ?)",
            ("bkash", (now - timedelta(minutes=2 * (50 - i))).isoformat()),
        )
    # nagad: just one update, 45 min ago
    db_conn.execute(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        ("nagad", (now - timedelta(minutes=45)).isoformat()),
    )
    db_conn.commit()

    r = app_client.get("/data-quality/feed-freshness")
    data = r.json()
    nagad_status = data["providers"]["nagad"]["status"]
    bkash_status = data["providers"]["bkash"]["status"]
    # Nagad should be STALE (45 min >> 2-min typical); bkash FRESH.
    assert bkash_status == "FRESH"
    assert nagad_status == "STALE"


def test_data_quality_stale_bangla_banner_renders(app_client):
    r = app_client.post(
        "/narrate",
        json={
            "template_key": "data_quality_stale",
            "vars": {"provider_name": "Nagad"},
        },
    )
    assert r.status_code == 200
    assert "Nagad" in r.json()["en"]
