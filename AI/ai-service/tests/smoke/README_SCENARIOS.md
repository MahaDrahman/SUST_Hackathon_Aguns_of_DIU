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
| A — Hidden provider shortage | `test_scenario_a_shortage.py` | Per-provider forecast + ingest updates EWMA + Bangla banner |
| B — Composite anomaly | `test_scenario_b_composite_anomaly.py` | Anomalies list shape + composite template + no forbidden language |
| C — Stale feed | `test_scenario_c_stale_feed.py` | Adaptive freshness correctly flags STALE |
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
  anomaly types actually fire on bkash. Inspect `data['anomalies']`
  directly.
- If Bangla text shows as boxes → check Noto Sans Bengali rendering on
  the target browser (a frontend concern).