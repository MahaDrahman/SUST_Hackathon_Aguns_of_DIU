# Commit: Phases 6 + 7 — Patterns 11-15, Regime-Aware Thresholds, Adaptive Calibration

**Date:** 2026-07-12
**What:** Two large AI-service feature drops land together because their
file-level entanglements (single `services/anomaly.py`, single
`data_access/repository.py`, single `tests/conftest.py` schema block)
make clean separation impractical without hand-crafted diffs.

## Phase 6 — Detector engine expansion

Adds the **5 missing Bangladesh-MFS detectors** + **regime-aware
threshold widening** for the noisy-rate detectors (1 and 2):

| # | Type | Detector |
|---|------|----------|
| 11 | `COUNTERPARTY_CONCENTRATION` | Pass-through behaviour + Gini |
| 12 | `BEHAVIORAL_DISTANCE` | Mahalanobis distance from 30-day baseline |
| 13 | `MULTI_ACCOUNT_LINKAGE` | Device fingerprint + co-activity + Jaccard |
| 14 | `GRAPH_COMMUNITY` | Louvain community + cross-community cash-out |
| 15 | `POST_FLAG_CHURN` | Velocity surge immediately after a flag |

Louvain replaces the older greedy_modularity for better community
boundaries (Pattern 14) — that's why `python-louvain` is in
`requirements.txt`.

**Regime-aware widening**: when `compute_regime()` reports
`RegimeEnum.VOLATILE` (Eid, salary week, festival spikes), detectors
1 and 2 widen their thresholds by `VOLATILE_THRESHOLD_MULT = 1.5` so
we don't drown the dashboard with false positives. Score is
normalized against the widened threshold so the on-wire severity
scale stays consistent.

Two new tables in the AI shadow schema:

- `behavioral_features` — read-through cache per
  `(agent, provider, as_of_date)`, consumed by Pattern 12.
- `regime_log` — appended every time `compute_regime()` runs;
  consumed by detectors 1 + 2.

## Phase 7 — Adaptive thresholds from analyst outcomes

**The premise**: we have no labelled fraud history, but the risk
analyst's existing actions *are* a labelled signal. When an analyst
marks an alert as confirmed / false-positive / inconclusive, they
are implicitly labelling whether the alert was worth their time.

**The mechanism**:

1. New `POST /outcomes` endpoint persists the analyst's decision in
   the new `anomaly_outcomes` table.
2. Every 20th outcome triggers `recompute_thresholds()`:
   - For each detector with ≥10 trailing-30-day outcomes:
     - If `precision@10 < 0.10` → multiply threshold by **1.2** (cap
       at 2.0). Detector is too noisy.
     - If `precision@10 > 0.40` (with ≥5 confirmed) → multiply by
       **0.9** (floor at 0.5). Detector is too quiet.
     - Otherwise unchanged.
   - Multipliers persisted in `active_thresholds`.
3. Detectors multiply their hardcoded threshold by
   `_active_multiplier(name)` at call time. The multiplier is
   cached in-memory (5-min TTL) so the DB isn't hit per request.

**Threaded into 4 detectors** (the ones that hardcode thresholds):
VELOCITY_SPIKE, REPEATED_AMOUNT, MULTI_ACCOUNT_LINKAGE,
BEHAVIORAL_DISTANCE. Each stamps `evidence.adaptive_multiplier` so
analysts can see why a detector fired (or didn't).

**New `GET /metrics/auto-calibration`** returns the trailing-30-day
outcome breakdown + the current multipliers. Frontend consumes this
in commit 4.

## Files changed (AI service)

### New
- `services/calibration.py` — pure `compute_new_thresholds` +
  side-effecting `recompute_thresholds` (with throttle counter)
- `routers/outcomes.py` — POST /outcomes + GET /metrics/auto-calibration
- `tests/test_calibration.py` — 13 unit tests for the math (caps,
  floors, sweet-spot, no-data, throttle)
- `tests/test_outcomes_router.py` — 6 e2e tests for the endpoints
- `tests/test_anomaly_11_counterparty.py` — Pattern 11
- `tests/test_anomaly_12_behavioral_distance.py` — Pattern 12
- `tests/test_anomaly_13_multi_account.py` — Pattern 13
- `tests/test_anomaly_14_graph_community.py` — Pattern 14
- `tests/test_anomaly_15_post_flag_churn.py` — Pattern 15

### Modified
- `services/anomaly.py` — 5 new detectors + `_ACTIVE_THRESHOLDS`
  cache + `_active_multiplier` threaded into 4 detectors +
  VOLATILE widening on detectors 1 + 2. Note: Phase-7 wiring lives
  in the same file as Phase-6 detectors; cleanly splitting the file
  isn't feasible without hand-edits.
- `data_access/repository.py` — Phase-6 helpers (regime_log,
  behavioral_features, graph community) + Phase-7 helpers
  (`record_outcome`, `outcomes_by_detector`,
  `get_active_thresholds`, `set_active_thresholds`). Also fixes a
  cross-connection visibility bug — `record_outcome` and
  `set_active_thresholds` now `conn.commit()` so other readers see
  the rows.
- `models/enums.py` — 5 new `AnomalyTypeEnum` values.
- `models/schemas.py` — new evidence fields + Phase-7
  `OutcomeIn` / `OutcomeAck` / `AutoCalibrationResponse`.
- `routers/anomalies.py` — passes the regime from the forecaster
  into the detector pipeline.
- `templates/response_map.json` — bilingual narratives for the 5
  new types.
- `app.py` — registers the `outcomes` router.

### Modified (test wiring)
- `tests/test_anomaly_abc.py` — added VOLATILE regime tests
- `tests/test_anomaly_6_time_geo.py` — Pattern 6a (odd-hour) was
  retired; 6b is the implausible-travel detector. Subsumed by
  Pattern 12.
- `tests/test_anomaly_combination.py` — extended for new detector
  union
- `tests/test_anomaly_router.py` — extended for new detector
  union
- `tests/test_edge_cases.py` — empty-DB tests for new detectors
- `tests/test_provider_boundary.py` — added legitimate
  cross-provider exemptions for Patterns 14 + 15 + the Phase-7
  calibration functions (calibration is global by design for v1)
- `tests/test_response_map.py` — extended for new types
- `tests/test_schemas.py` — extended for new types

### Deleted
- `tests/test_anomaly_10_cross_provider.py` — Pattern 10 was
  retired; replaced by Patterns 11-15.
- `tests/test_anomaly_d_structuring.py` — Pattern D was retired.

## Note on schema

The `behavioral_features`, `regime_log`, `anomaly_outcomes`, and
`active_thresholds` tables are already declared in
`AI/ai-service/data_access/connection.py` from the Phase-5 commit
(commit `fbbd5fd`) because the schema block is one additive
migration. The repository helpers and routers that *populate* and
*read* those tables land in this commit.

## Verification

- `pytest -q` → **240 passed** (was 198 before; 42 new tests)
- All 13 detector types exercised end-to-end
- POST /outcomes + GET /metrics/auto-calibration round-trips
  cleanly
- 20-outcome throttle verified
- MULTIPLIER caps at 2.0 and floors at 0.5 verified in math tests

## Out of scope (still)

- Per-(detector, provider) multipliers — v1 is global per detector
- Bayesian smoothing — `±20%` step is fine for the demo
- Auto-rollback when a tuned multiplier breaks calibration — needs
  holdout machinery, skip for hackathon