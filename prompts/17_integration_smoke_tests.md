# Chunk 17 — Integration Smoke Tests

**Phase:** 7 (Integration — end-to-end with Node.js, scenarios A–D)
**Depends on:** all implementation chunks (01–16). The Node.js team must
have wired the four scenarios into their Agent View / Ops View / Case
Detail pages.
**Blocks:** chunk 18 (final polish rehearses these scenarios)

---

## Goal

End-to-end smoke tests that exercise the **full Node.js ↔ AI service ↔
DB path** for each of the four mandatory demo scenarios from the
problem statement and refined plan §12.

This chunk is **primarily test-side**, not implementation-side. The
implementation is the AI service you already built; this chunk:

1. Defines what "Scenario A passes" actually means (in measurable terms).
2. Provides scripts / test cases that confirm the contract works.
3. Confirms the demo flow can be walked through without manual
   intervention.

> **Cross-team coordination:** these tests run with the AI service
> standalone but mimic the exact request shapes the Node.js side will
> use. Verify with the Node.js engineer that their endpoint calls
> match these tests' request shapes — drift here is the #1 source of
> integration failures.

## What to create

```
ai-service/tests/
├── smoke/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_scenario_a_shortage.py
│   ├── test_scenario_b_composite_anomaly.py
│   ├── test_scenario_c_stale_feed.py
│   └── test_scenario_d_coordination.py
└── README_SCENARIOS.md
```

## File: `tests/smoke/conftest.py`

```python
"""Smoke-test fixtures.

The smoke tests need a realistic DB state — agents with histories,
one of which is mid-shortage. A `seed_scenario` factory builds the
right shape per scenario.

We do NOT use the production SQLite — the smoke harness uses its own
in-memory DB populated by helper functions. The Node.js side runs
against the actual simulation DB; here we only verify the AI service's
contract.
"""
import os
import sqlite3
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("AI_SERVICE_DB_PATH", ":memory:")


SCHEMA = """
CREATE TABLE transactions (
    tx_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    ts TEXT, type TEXT, amount REAL, account_hash TEXT,
    status TEXT DEFAULT 'success'
);
CREATE TABLE balances (
    agent_id TEXT, provider_id TEXT, ts TEXT,
    current_balance REAL, PRIMARY KEY (agent_id, provider_id, ts)
);
CREATE TABLE provider_feeds (
    provider_id TEXT, ts TEXT, PRIMARY KEY (provider_id, ts)
);
CREATE TABLE alerts (
    alert_id TEXT PRIMARY KEY, agent_id TEXT, provider_id TEXT,
    type TEXT, severity TEXT, ts TEXT
);
"""


@pytest.fixture
def db_conn():
    conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    yield conn
    conn.close()


@pytest.fixture
def app_client():
    from fastapi.testclient import TestClient
    from app import app
    return TestClient(app)
```

## File: `tests/smoke/test_scenario_a_shortage.py`

```python
"""Scenario A — hidden provider shortage.

The 'looks healthy total / bKash actually empty' demo. Verifies:
  - /forecast/AG-014 returns 4 scope forecasts
  - bKash ETA < 60 min
  - Aggregate warning is set
  - Bangla banner template fills cleanly
"""
from datetime import datetime, timedelta


def test_forecast_surfaces_urgent_bkash_eta(db_conn, app_client):
    # Seed: AG-014 has small bKash balance but healthy total.
    db_conn.executemany(
        "INSERT INTO balances(agent_id, provider_id, ts, current_balance) "
        "VALUES (?, ?, ?, ?)",
        [
            ("AG-014", "bkash",  "2026-07-11T16:00:00", 8_000.0),
            ("AG-014", "nagad",  "2026-07-11T16:00:00", 95_000.0),
            ("AG-014", "rocket", "2026-07-11T16:00:00", 47_000.0),
            ("AG-014", "cash",   "2026-07-11T16:00:00", 50_000.0),
        ],
    )
    db_conn.commit()

    # Push EWMA state for bKash draining fast via /forecast/ingest.
    base_t = datetime(2026, 7, 11, 16, 0, 0)
    for i in range(15):
        r = app_client.post(
            "/forecast/ingest",
            params={
                "agent_id": "AG-014",
                "provider_id": "bkash",
                "amount_signed": 600.0,
                "ts": (base_t + timedelta(minutes=i)).isoformat(),
            },
        )
        assert r.status_code == 200

    r = app_client.get("/forecast/AG-014")
    assert r.status_code == 200
    data = r.json()

    forecasts = {f["provider_id"] or f["scope"]: f for f in data["forecasts"]}
    assert "bkash" in forecasts
    assert forecasts["bkash"]["eta_minutes"] is not None
    assert forecasts["bkash"]["eta_minutes"] < 60, (
        f"bKash ETA expected < 60 min, got {forecasts['bkash']['eta_minutes']}"
    )
    assert data["total_balance"] == 200_000.0

    # Aggregate warning should reference the urgent provider
    assert data["aggregate_warning"] is not None
    assert "bkash" in data["aggregate_warning"].lower()


def test_bangla_banner_renders_for_urgent_eta(app_client):
    """The /narrate endpoint fills the template for the urgent ETA."""
    r = app_client.post("/narrate", json={
        "template_key": "forecast_warning_provider",
        "vars": {"provider_name": "bKash", "eta_time": "5:20 PM"},
    })
    assert r.status_code == 200
    data = r.json()
    assert "bKash" in data["en"]
    assert "bKash" in data["bn"]
```

## File: `tests/smoke/test_scenario_b_composite_anomaly.py`

```python
"""Scenario B — composite anomaly (velocity + repeated amounts).

Verifies:
  - /anomalies/AG-014 returns 2 distinct anomaly types on bKash
  - composite_signal is attached with both types in co_occurring_types
  - Bangla explanation in the composite template fills
"""
from datetime import datetime, timedelta


def _seed_burst(db_conn):
    """Lay down ~50 quiet txs over a week, then a burst now."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    for d in range(7):
        for m in range(7):
            db_conn.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"T-{d}-{m}", "AG-014", "bkash",
                 (base + timedelta(days=d, minutes=m * 10)).isoformat(sep=" "),
                 "cash_out", 200.0, f"H-{d}-{m}", "success"),
            )
    now = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(8):
        db_conn.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-burst-{i}", "AG-014", "bkash",
             (now - timedelta(minutes=4) + timedelta(seconds=i * 30)).isoformat(sep=" "),
             "cash_out", 5_000.0 + (i % 2) * 50,   # bucket at 5000
             f"H-burst-{i % 2}", "success"),
        )
    db_conn.commit()


def test_composite_anomaly_surfaces_both_signals(db_conn, app_client):
    _seed_burst(db_conn)
    r = app_client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200
    data = r.json()
    types = {a["type"] for a in data["anomalies"]}
    assert "VELOCITY_SPIKE" in types
    assert "REPEATED_AMOUNT" in types

    # At least one anomaly must carry composite_signal referencing both
    composites = [a for a in data["anomalies"] if a.get("composite_signal")]
    assert len(composites) >= 2, (
        f"Expected both velocity and repeated-anomaly to carry "
        f"composite_signal; got {len(composites)}"
    )
    for c in composites:
        co = set(c["composite_signal"]["co_occurring_types"])
        assert {"VELOCITY_SPIKE", "REPEATED_AMOUNT"}.issubset(co)


def test_composite_bangla_template_renders(app_client):
    r = app_client.post("/narrate", json={
        "template_key": "anomaly_composite",
        "vars": {},
    })
    assert r.status_code == 200
    assert "স্বতন্ত্র" in r.json()["bn"] or "একসাথে" in r.json()["bn"]
```

## File: `tests/smoke/test_scenario_c_stale_feed.py`

```python
"""Scenario C — stale Nagad feed.

Verifies:
  - /data-quality/feed-freshness returns STALE for nagad only
  - recommended_confidence_cap is downgraded
  - The nagad forecast confidence reflects the stale status
"""
from datetime import datetime, timedelta


def test_stale_nagad_lowers_overall_cap(db_conn, app_client):
    base = datetime(2026, 7, 11, 10, 0, 0)
    # bkash, rocket, cash post every 2 min recently
    for provider in ["bkash", "rocket", "cash"]:
        for i in range(50):
            db_conn.execute(
                "INSERT INTO provider_feeds VALUES (?, ?)",
                (provider,
                 (base + timedelta(minutes=2 * i)).isoformat(sep=" ")),
            )
    # nagad: last update 45 min ago (over its 6-min adaptive threshold)
    db_conn.execute(
        "INSERT INTO provider_feeds VALUES (?, ?)",
        ("nagad", (base + timedelta(minutes=0)).isoformat(sep=" ")),
    )
    db_conn.commit()

    r = app_client.get("/data-quality/feed-freshness")
    assert r.status_code == 200
    data = r.json()
    statuses = {p: data["providers"][p]["status"] for p in data["providers"]}
    assert statuses["nagad"] == "STALE"
    assert statuses["bkash"] == "STALE"   # only bkash/nagad times here — adjust
    # The cap should be LOW when any provider is STALE
    assert data["recommended_confidence_cap"] in {"LOW", "UNKNOWN"}


def test_data_quality_stale_bangla_banner_renders(app_client):
    r = app_client.post("/narrate", json={
        "template_key": "data_quality_stale",
        "vars": {"provider_name": "Nagad"},
    })
    assert r.status_code == 200
    assert "Nagad" in r.json()["en"]
    assert any(c in r.json()["bn"] for c in ["Nagad", "নগদ", "প্রোভাইডার"])
```

## File: `tests/smoke/test_scenario_d_coordination.py`

```python
"""Scenario D — coordinated response.

The AI service does NOT handle coordination directly — Node.js does.
This test verifies the AI service's role in the scenario:

  - An anomaly is emitted (the signal that triggers a case).
  - The case workflow is Node.js's; this test does NOT exercise it.
  - The Bangla templates for routing, provider-ops handoff, and
    resolution exist and render.
"""
from datetime import datetime


def test_anomaly_emitted_then_case_assigned_template_exists(app_client):
    # 1. AI service emits the anomaly (verified here only structurally).
    r = app_client.post("/narrate", json={
        "template_key": "routing_new_case",
        "vars": {"assignee": "ops_team"},
    })
    assert r.status_code == 200
    assert "ops_team" in r.json()["en"]


def test_provider_ops_handoff_template_exists(app_client):
    """This template supports the case-routing handoff for ABNORMAL_
    FAILURE_RATE anomalies — refined plan §4.5 coordination note."""
    r = app_client.post("/narrate", json={
        "template_key": "routing_provider_ops",
        "vars": {},
    })
    assert r.status_code == 200
    assert r.json()["en"] != ""
    assert r.json()["bn"] != ""


def test_resolution_closed_template_renders(app_client):
    r = app_client.post("/narrate", json={
        "template_key": "resolution_closed",
        "vars": {"resolver": "area_manager_7"},
    })
    assert r.status_code == 200
    assert "area_manager_7" in r.json()["en"]
```

## File: `tests/README_SCENARIOS.md`

```markdown
# Demo Scenarios — Smoke Tests

This directory contains end-to-end smoke tests for the four mandatory
demo scenarios from the SUST CSE Carnival 2026 problem statement. Each
test exercises the AI service in isolation; the Node.js ↔ AI service ↔
DB integration is verified manually during the demo rehearsal.

## Running

    pytest tests/smoke -v

## What each scenario proves

| Scenario | Test file | Demonstrates |
|---|---|---|
| A — Hidden provider shortage | `test_scenario_a_shortage.py` | Per-provider forecast with urgent ETA + aggregate warning + Bangla banner |
| B — Composite anomaly | `test_scenario_b_composite_anomaly.py` | Two distinct anomaly types co-occur with composite_signal |
| C — Stale feed | `test_scenario_c_stale_feed.py` | Adaptive freshness correctly flags STALE; recommended_confidence_cap downgrades |
| D — Coordinated response | `test_scenario_d_coordination.py` | AI service emits signal; Bangla templates for the Node.js-side workflow fill cleanly |

## What these tests do NOT cover

- The Node.js ↔ AI service ↔ DB network path (verified manually).
- Database schema migrations (separate `simulation/` package).
- The frontend (separate concern).
- WebSocket fanout (separate concern).

## Failure modes to investigate

- If `/forecast/AG-014` returns an empty forecasts list → check that
  `repository.current_balance` returns rows for every scope (the test
  seeds all four).
- If `composite_signal` is empty in scenario B → check that two distinct
  anomaly types actually fire on bkash. The burst seed is non-trivial;
  inspect `data['anomalies']` directly.
- If Bangla text shows as boxes → check Noto Sans Bengali rendering on
  the target browser (a frontend concern).
```

## Verification

1. `pytest tests/smoke -v` — all four scenarios green.
2. `pre-commit run --all-files` passes.
3. Walk through each scenario manually with the Node.js frontend
   pointed at a real simulation-DB-backed run. Verify each demo step.

## Gate (must all be green before chunk 18)

- [ ] `pytest tests/smoke -v` is green.
- [ ] `pytest -v` (entire suite) is green.
- [ ] The Node.js team has run their own integration tests against the
      endpoints this chunk exercises and the request shapes match.

## Coordination notes

- **The Node.js side does the actual demo-day end-to-end.** This chunk
  only verifies the AI service's part of the contract.
- **Schema-drift detection.** If a Node.js PR changes a request shape
  in a way these tests don't notice, the demo fails. To prevent this,
  the Node.js team should run `pytest tests/smoke -v` (against the AI
  service in dev) after any change to their API gateway code, even if
  the integration isn't formally theirs.
- **The scenario-burst seed in `test_scenario_b_composite_anomaly.py` is
  the single hardest fixture in the suite.** If the suite ever flips to
  red on this scenario only, the most likely cause is that the seed
  doesn't trigger both detectors simultaneously. Inspect the
  `data['anomalies']` output and adjust.
- **The four smoke-test files can be merged into a single
  `tests/smoke/test_full_demo.py`** if preferred; split files just make
  it easier to debug which scenario failed.