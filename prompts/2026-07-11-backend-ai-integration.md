# Commit: Backend ↔ AI Service Integration

**Date:** 2026-07-11
**What:** Wire the Node.js/Express backend to the Python FastAPI AI
microservice so every forecast, projection, and anomaly detection
flows through AI when reachable, with graceful local-fallback when not.

## Context

Co-developer shipped the backend today (`backend/`, ~1062 LOC of
hand-rolled forecasting + alert math in `schemas/index.ts`). The AI
service (`AI/ai-service/`) is already production-ready: 198 tests,
10 fraud detectors, EWMA forecaster, bilingual response map. Goal:
bridge the two so the backend delegates to AI while staying reachable
on its own when AI is down.

## Decisions (user-confirmed)

1. **Deployment:** separate processes — backend on :8000, AI on :8001.
2. **Degraded mode:** keep hand-rolled math as fallback inside
   `getProjectionLocal`.
3. **API surface:** replace existing `/projection` + `/alerts/scan`
   to call AI *and* add 4 new endpoints that proxy AI raw responses.

## Architecture: dual-DB with shadow translator

The AI service expects `transactions(tx_id TEXT, provider_id TEXT,
account_hash TEXT, ...)` — TEXT pk, enum provider, hashed account.
Backend's table is `transactions(id INTEGER PK, provider_id INTEGER,
account_id TEXT, ...)` — different types, different column names.
SQL views can't bridge type mismatches.

**Solution:** shadow DB at `ai_shadow.db` that mirrors backend's
authoritative writes into AI's schema. Backend keeps `hackathon.db`
authoritative; AI reads `ai_shadow.db` via `AI_SERVICE_DB_PATH`.
`ai-shadow.ts` translates schema on every write
(`syncTransactionToShadow`) and one-shot backfills from existing rows
on first boot.

One-way sync: backend → shadow. AI never writes to the source-of-truth
tables — only to its own `balances`/`provider_feeds` (which shadow
doesn't need; those exist in AI's separate table family).

## Changes

### New
- `backend/apis/ai-client.ts` (346 LOC) — typed fetch wrapper around
  the AI service. 500ms timeout via AbortController, retry=1 on
  transient 5xx/ECONNREFUSED, returns null on terminal failure. ID
  maps built once at boot from `SELECT id, name FROM providers`;
  `agentIdToString(14) → 'AG-014'`, `providerIdToName(1) → 'bkash'`.
  Methods: `healthCheck`, `getForecast`, `getAnomalies`,
  `ingestTransaction` (fire-and-forget), `narrate`, `getDataQuality`,
  `anomalyCount`.
- `backend/apis/ai-shadow.ts` (236 LOC) — opens shadow DB, applies AI
  schema, first-boot backfill (transactions + provider_balances).
  `syncTransactionToShadow(args)` idempotent via `tx_id` PK.
- `backend/middlewares/degraded-mode.ts` (57 LOC) — flag + rate-limited
  warn helper.
- `backend/scripts/verify-ai-bridge.sh` (208 LOC) — end-to-end smoke.
- `backend/tests/integration-ai-bridge.test.ts` (226 LOC) — jest-free
  subprocess-based test, gated by `AI_INTEGRATION_RUN=1`.
- `AI/ai-service/.env.example` — documents shadow DB path.

### Modified
- `backend/schemas/index.ts` — async `getProjection` (prefers AI,
  `getProjectionLocal` fallback with `_degraded: true`). async
  `autoGenerateAlerts` that: (1) calls AI for forecast + anomalies,
  (2) persists liquidity alerts in legacy shape (consuming AI's
  burn-rate forecast), (3) persists anomaly alerts with full AI
  metadata (`ai_anomaly_id`, `ai_type`, `ai_score`, `ai_threshold`,
  `ai_explanation_en/bn`, `ai_recommendation`, `ai_followup_action`),
  (4) auto-resolves stale alerts when projection returns healthy.
  `createTransaction` writes through to shadow DB and fires
  fire-and-forget ingest to AI.
- `backend/apis/operations.ts` — `await` on now-async callers; 4 new
  handlers (`getForecast`, `getAnomalies`, `narrate`, `getDataQuality`)
  that return 503 + `code: 'AI_DOWN'` when AI is unreachable.
- `backend/routes/operations.ts` — 4 new endpoints wired.
- `backend/controllers/index.ts` — registers the 4 new handlers.
- `backend/app.ts` — fixed boot ordering bug (initDb must run before
  initAiShadow). Boot now: initDb → initAiShadow → aiClient.loadIdMaps
  → aiClient.healthCheck → app.listen. Logs `ai=up|down`.
- `backend/package.json` — bumped `jsonwebtoken` to ^9.0.3 to fix a
  Node v26 `SlowBuffer.prototype` boot crash.
- `backend/tsconfig.json` — excludes `tests/**` from strict typecheck
  (jest globals need their own type config).
- `backend/.env.example` — added `AI_SERVICE_URL`, `AI_SERVICE_TIMEOUT_MS`,
  `AI_SHADOW_DB_PATH`.
- `.gitignore` (new at repo root) — excludes dev tooling
  (`.cortexkit/`, `.slim/`, `data/`, empty root `package-lock.json`).

## Anomaly type mapping

11 AI anomaly types → backend's 3 alert types:
- `BALANCE_CONFLICT` → `data_issue` (owner: `area_manager`)
- `ABNORMAL_FAILURE_RATE` → `anomaly` (owner: `central_ops`)
- All others → `anomaly` (owner: `risk_analyst`)

Severity: `LOW|MEDIUM|HIGH` → `low|medium|high`. AI never emits
`critical`; the workflow verb (`escalate_area_manager`, etc.) carries
the escalation signal separately.

## Verification

`backend/scripts/verify-ai-bridge.sh` — **23 pass, 0 fail**, including:

- AI service starts, reads shadow DB
- Backend boots, creates shadow DB, runs health check
- 5×৳999 burst → REPEATED_AMOUNT detected → 6 anomaly alerts persisted
  with full AI metadata (anomaly_id, score, bilingual explanations,
  followup_action)
- All 4 proxy endpoints return real AI data: forecast, anomalies,
  narrate, data-quality
- Projection reports `_degraded: false`
- After killing AI: proxy endpoints return 503; projection still
  serves data via local fallback

TypeScript compile (`tsc --noEmit`) clean.

## Risk notes

- The shadow DB is a mirror — both files must be readable; if either
  is locked (WAL contention), ingest silently fails (the
  `rateLimitedWarn` helper throttles to 1/min to avoid log floods).
- `ingestTransaction` is fire-and-forget by design — AI's EWMA will
  catch up on the next `/forecast` call regardless. Dropped ingests
  are not retried.
- The AI's narrative templates use keys like
  `REPEATED_AMOUNT:HIGH:requires_review` (composite), not simple
  template names. The frontend can use `ai_explanation_en/bn` directly
  (pre-rendered) or call `/narrate` with the composite key.
- Backend's degraded flag is set at boot only — sustained AI outages
  require a backend restart to flip the flag. In production a periodic
  re-probe would be a useful follow-up.
