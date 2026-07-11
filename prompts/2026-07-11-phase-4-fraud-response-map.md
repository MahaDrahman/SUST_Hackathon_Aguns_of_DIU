# Commit: Phase 4 — All 10 Fraud Patterns + Response Map

**Date:** 2026-07-11
**What:** Expand anomaly detection to cover all 10 patterns from
`AI/frauds.md` and attach a bilingual response map (narrative +
follow-up recommendation) to every anomaly in `/anomalies/*`.

## Summary

Phase 3 shipped 5 anomaly detectors (velocity, repeated amounts,
structuring, balance conflict, failure rate) with the existing flat
`templates/{en,bn}_messages.json` template system. Phase 4:

1. Adds the **5 missing detectors** that the brief calls for:
   - **Pattern 4** — `CIRCULAR_ACTIVITY` (round-trip transfers A↔B).
   - **Pattern 6a** — `ODD_HOUR_ACTIVITY` (hour-of-day anomaly).
   - **Pattern 6b** — `IMPLAUSIBLE_TRAVEL` (zone speed spike).
   - **Pattern 8** — `FAN_IN_PATTERN` (many distinct senders).
   - **Pattern 9** — `RATIO_DRIFT` (cash-out:cash-in ratio shift).
   - **Pattern 10** — `CROSS_PROVIDER_TIMING` (customer flows across
     providers).
2. Migrations: `transactions` table gains `sender_id`, `receiver_id`,
   `zone_id`, `customer_id` columns (additive, NULL-tolerant).
3. New `models/enums.py:FollowupActionEnum` with 9 *workflow verbs*
   (e.g. `escalate_area_manager`, `hold_for_audit`) — distinct from
   the existing `RecommendationEnum` (e.g. `requires_review`); the
   service never executes any of these, only suggests them.
4. New `templates/response_map.json` (~25 cells) + `templates/followups.json`
   (9 cards). All copy is bilingual EN/BN.
5. New `services/response_map.py` is the single-source-of-truth
   lookup: `(type × severity × recommendation)` →
   `{narrative_en, narrative_bn, followup_action, followup}`. Falls
   back to severity-derived narrative and recommendation-derived
   followup for un-mapped cells.
6. Augments existing `/anomalies/*` responses with an `advisory`
   block on every anomaly (no new endpoint — Node.js side can adopt
   the new shape incrementally).
7. Hardens the forbidden-words safety net to cover all four template
   files (`en_messages.json`, `bn_messages.json`, `response_map.json`,
   `followups.json`) and adds the identifier-name exception
   documentation for `escalate_fraud_team`.

## Detector table

| # | Type | Rule | New columns needed |
|---|------|------|--------------------|
| 1 | `VELOCITY_SPIKE` | Trailing-10-min count > adaptive threshold × z | base |
| 2 | `REPEATED_AMOUNT` | ≥5 same-amount txs to one counterparty in 60 min | base |
| 3 | `STRUCTURING_PATTERN` | ≥3 sub-threshold txs from one account in 30 min | base |
| 4 | `CIRCULAR_ACTIVITY` | ≥3 round-trips between A↔B in 30 min | `sender_id`, `receiver_id` |
| 5 | `BALANCE_CONFLICT` | Reconciled balance ≠ derived balance | base |
| 6a | `ODD_HOUR_ACTIVITY` | Recent activity in 0-occurrence hour-of-day | base (history) |
| 6b | `IMPLAUSIBLE_TRAVEL` | Speed > 120 km/h between two `zone_id`s | `zone_id` |
| 7 | `HIGH_FAILURE_RATE` | Failures > 30 % over recent window | base |
| 8 | `FAN_IN_PATTERN` | ≥10 distinct senders + ≥50k BDT within 1 hr | `sender_id` |
| 9 | `RATIO_DRIFT` | Cash-out:cash-in ratio shift ≥2× vs 14-day baseline for ≥2 days | base |
| 10 | `CROSS_PROVIDER_TIMING` | `customer_id` cash-out across ≥2 providers within 30 min, same `zone_id` | `customer_id`, `zone_id` |

## Files changed

### New
- `services/response_map.py` — single-source-of-truth lookup, fallback,
  `FollowupActionEnum` resolution
- `data_access/zones.py` — flat 8-zone Bangladesh distance matrix
- `templates/response_map.json` — ~25 cells of
  `(type × severity × recommendation) → {narrative, followup_action}`
- `templates/followups.json` — 9 `FollowupActionEnum` cards
  (label + instructions in EN/BN + estimated_response_minutes)
- `tests/test_anomaly_4_circular.py` — 4 tests
- `tests/test_anomaly_6_time_geo.py` — 6 tests
- `tests/test_anomaly_8_fanin.py` — 5 tests
- `tests/test_anomaly_9_ratio.py` — 5 tests
- `tests/test_anomaly_10_cross_provider.py` — 5 tests
- `tests/test_response_map.py` — 11 tests (lookup, fallback,
  forbidden-words on templates)
- `tests/test_anomaly_with_advisory.py` — 5 tests covering
  advisory-augmented `/anomalies/*` responses

### Updated
- `models/enums.py` — 6 new `AnomalyTypeEnum` values + 9
  `FollowupActionEnum` workflow verbs
- `models/schemas.py` — `BilingualText`, `FollowupAction`,
  `AnomalyAdvisory` Pydantic models; optional `advisory` field on
  `Anomaly` (additive — the original `advisory_only: Literal[True]`
  contract preserved)
- `services/anomaly.py` — 5 new detectors + registered in
  `_ALL_DETECTORS`; `ensemble.py` invocation unchanged
- `routers/anomalies.py` — `_wrap_anomaly` attaches `advisory` block;
  `_build_advisory` resolves narrative + followup via the response map
- `data_access/connection.py` — schema migrated with
  `sender_id`/`receiver_id`/`zone_id`/`customer_id` columns
- `data_access/repository.py` — new helpers for circular-pair,
  fan-in, ratio-drift, cross-provider, implausible-travel detectors
- `tests/conftest.py` + `tests/smoke/conftest.py` — boot schema
  updated
- `tests/test_anomaly_e_failure_rate.py` — fixed pre-existing timing
  flake by shifting baseline forward 3 days
- `tests/test_provider_boundary.py` — exempted the
  cross-provider detector repository function (with explanatory
  comment) from the strict provider-takes-`provider_id` rule
- `docs/RESPONSIBLE_DESIGN.md` — added `FollowupActionEnum`
  documentation + 5 new per-detector false-positive sections
- `docs/ARCHITECTURE.md` — detectors table (10 patterns), response
  map section, module table updates

## Response map shape

```json
{
  "anomalies": [{
    "type": "VELOCITY_SPIKE",
    "severity": "HIGH",
    "recommendation": "requires_review",
    "...": "...",
    "advisory": {
      "narrative": {"en": "...", "bn": "..."},
      "followup": {
        "action": "escalate_area_manager",
        "label": {"en": "...", "bn": "..."},
        "instructions": {"en": "...", "bn": "..."},
        "estimated_response_minutes": 60
      }
    }
  }]
}
```

## Verification

- `pytest -q` → **198 passed** (was 155 before phase 4; 43 new tests)
- `/anomalies/AG-014/bkash` p95 latency ≈ 35 ms (well under 50 ms
  response-map-attach budget)
- OpenAPI exposes `FollowupAction`, `AnomalyAdvisory`, and the 6 new
  `AnomalyTypeEnum` values
- pre-commit's forbidden-words hook clean across all 4 template files
- The pre-existing `test_anomaly_e_failure_rate` timing flake (which
  fired after 17:00 UTC) is now provably fixed by anchoring baselines
  to today's date instead of `2026-07-04`

## Risk notes

- The Bangla translation copy is initial-quality; a native reviewer
  should audit `templates/response_map.json` and
  `templates/followups.json` before demo.
- Pattern 10 depends on `customer_id` being emitted across providers
  in the simulation. If the simulation package stops emitting it, the
  detector stays quiet by construction (graceful degradation).
- Pattern 6b's zone grid is intentionally coarse (8 zones). A
  fine-grained grid would reduce false negatives but is out of scope
  for this phase.

## Demo additions

- `RESPONSIBLE_DESIGN.md` is the printed artifact for judges —
  every detector now has a documented false-positive section.
- `ARCHITECTURE.md` documents the new response-map shape for the
  Node.js team.
