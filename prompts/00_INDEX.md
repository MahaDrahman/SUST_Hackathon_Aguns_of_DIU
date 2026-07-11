# AI Service — Implementation Chunks Index

This directory contains the **AI service** portion of the SUST CSE Carnival
2026 hackathon project, broken into dependency-ordered implementation chunks.
Each chunk is a self-contained unit of work that can be handed to an agent
independently.

The full design rationale and critique of the original plan lives in
`../AI_SERVICE_PLAN_REFINED.md`.

---

## How to use this set

1. **Work in order.** Each chunk has a `Phase:` tag. The order is by
   dependency and risk — do not skip ahead.
2. **Read the chunk's `Inputs` and `Outputs`.** An agent should never need
   to read `AI_SERVICE_PLAN_REFINED.md` directly; the relevant section is
   inlined.
3. **Respect the `Gate`.** Each chunk lists the exit conditions that must
   be green before starting the next chunk.
4. **One PR per chunk** (or group tightly-coupled chunks).

---

## Chunk Index

| # | File | Phase | Purpose | Schema-impact? | Est. size |
|---|---|---|---|---|---|
| 00 | `00_INDEX.md` (this file) | — | Reading instructions | — | — |
| 01 | `01_project_skeleton.md` | 0 | Repo layout, env, docker, pre-commit hooks | No | S |
| 02 | `02_pydantic_schemas_and_enums.md` | 1 | All Pydantic models + Enums (source of truth) | **Yes — full** | M |
| 03 | `03_data_access_layer.md` | 2 | Read-only DB queries + provider isolation + Bangladesh holidays | No | M |
| 04 | `04_forecaster_service.md` | 3 | EWMA burn-rate forecaster + seasonal-naive blend + regime detection | Yes — additive | L |
| 05 | `05_forecast_router.md` | 3 | `/forecast` endpoints + what-if multipliers + `/forecast/ingest` | Yes — additive | S |
| 06 | `06_anomaly_detectors_abce.md` | 4 | Detectors A, B, C on adaptive per-entity thresholds | Yes — additive | M |
| 07 | `07_anomaly_detector_d_structuring.md` | 4 | Structuring / splitting detector | Yes — additive | S |
| 08 | `08_anomaly_detector_e_failure_rate.md` | 4 | Abnormal failure rate detector (depends on `transactions.status`) | Yes — additive | S |
| 09 | `09_anomaly_ensemble_combiner.md` | 4 | `combine_anomalies` — noisy-OR composite signal layer | Yes — additive | S |
| 10 | `10_anomaly_router.md` | 4 | `/anomalies` endpoints + batch endpoint + scenarios B demo | Yes — additive | S |
| 11 | `11_data_quality_service.md` | 5 | Adaptive feed-freshness + conflict log + scenario C demo | Yes — additive | S |
| 12 | `12_narration_templates_and_router.md` | 5 | 17 templates + `/narrate` endpoint + Noto font check | Yes — additive | S |
| 13 | `13_metrics_routes.md` | 6 | Lead-time, precision@K, calibration, ablation, latency endpoints | Yes — additive | M |
| 14 | `14_eval_script_and_validation.md` | 6 | `metrics/eval.py` writes `VALIDATION.md` | No | S |
| 15 | `15_observability_and_logging.md` | 7 | Structured logs, request IDs, `/health` | No | S |
| 16 | `16_responsible_design_and_docs.md` | 9 | `RESPONSIBLE_DESIGN.md`, `ARCHITECTURE.md`, `DATA_NOTE.md`, edge-case sweeps | No | S |
| 17 | `17_integration_smoke_tests.md` | 7 | Node.js ↔ AI service integration tests, scenario A–D end-to-end | No | M |
| 18 | `18_final_polish_and_demo.md` | 10–11 | README, demo script, pre-commit audit, tag submission | No | S |

**Total: 18 chunks plus the index.**

---

## Cross-cutting concerns

- A. Provider isolation — every query takes `provider_id`.
- B. Safety / advisory language — pre-commit grep `fraud|guilty|attack|block|freeze`.
- C. Read-only AI service — DB user SELECT-only; never declares fraud.
- D. Determinism — EWMA is closed-form and deterministic per (agent, provider).
- E. Pydantic-as-source-of-truth — Node.js regenerates TS from `/openapi.json`.

---

## Hard coordination points

1. **`transactions.status` column** — Detector E needs it. If it does
   not exist by the time chunk 08 starts, that becomes the
   highest-priority coordination ask, not a chunk-08 fix.
2. **`AI_SERVICE_URL` and 500ms timeout** — Node.js consumer budgets
   500ms for AI service calls; chunks 04, 05, 09, 10, 13 must keep
   p95 latency under that.
3. **`/openapi.json` available in production mode** — Node.js
   regenerates TS types from this. Do not disable the schema
   endpoint.