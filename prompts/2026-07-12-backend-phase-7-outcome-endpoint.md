# Commit: Phase 7 (Backend) — Outcome Ingestion Endpoint + AI Forwarding

**Date:** 2026-07-12
**What:** Backend counterpart to the AI service's adaptive calibration
loop. Adds a `POST /operations/alerts/:id/resolve` endpoint that
records the analyst's outcome and fire-and-forwards it to the AI
service's `POST /outcomes`. Plus a `GET /operations/calibration`
proxy for the frontend dashboard.

## Why

The AI service's calibration tuner needs the analyst's decisions to
close the loop. The backend is the natural ingress point because:
1. The audit trail (`alert_history`) is the source of truth.
2. The JWT-authenticated actor info (role + phone) is already on the
   request, so we know who decided.
3. The fire-and-forget pattern to the AI service is already
   established (`ingestTransaction`).

## What landed

### New `requireRole(...allowed)` middleware

Next to the existing `requireAdmin`, a generic role guard that
accepts a list of allowed roles. The Phase-7 `/resolve` route uses
`requireRole('admin', 'risk_analyst')` — risk analysts are the
primary user of outcome actions, but admins can also resolve.

### New schema helpers (in `backend/schemas/index.ts`)

> **Note**: these landed in the previous (Phase-5) commit because
> `schemas/index.ts` was one cohesive file-level rewrite. The
> helpers themselves are:

- `resolveAlertWithOutcome(id, outcome, note?, actor_role?,
  actor_name?)` — mirrors `markAlertSeen`'s audit-trail pattern:
  UPDATE `alerts.status = 'resolved'` + INSERT one `alert_history`
  row with `action = "resolve_<outcome>"`. Returns `{ changed,
  reason, outcome }`.
- `ai_anomaly_id_lookup(id)` — pulls `evidence_json.ai_anomaly_id`
  from the alert row. The AI service uses this same id on its side
  to find the outcome that matches the anomaly it generated.
- `latestOutcomeForAlert(id)` — single-row SELECT for the most
  recent `resolve_*` action. Used by the LEFT JOIN in `getAlerts`
  to populate `latest_outcome` on the listing endpoint (no second
  round-trip).
- `getAlerts` SQL extended with a correlated subquery to compute
  `latest_outcome` per row.

### `sendTransaction` now persists `device_hash`

The Phase-5 schema parameter is finally wired through the route:
the route reads `device_hash` from the request body and passes it
to `createTransaction`, which derives one via `deriveDeviceHash()`
when the caller omits it.

### New route: `POST /operations/alerts/:id/resolve`

Body: `{ outcome: 'confirmed' | 'false_positive' | 'inconclusive',
note?: string }`. Auth: any `admin` or `risk_analyst`. The handler:

1. Validates `outcome` is one of the three enum values.
2. Pulls actor info from the JWT (overriding any body hints) — same
   pattern as `markAlertSeen`.
3. Calls `resolveAlertWithOutcome` to commit the audit row.
4. Looks up the alert's `ai_anomaly_id` via `ai_anomaly_id_lookup`.
5. If found, fire-and-forgets to `aiClient.reportOutcome(...)`. The
   AI service's recompute fires on the 20th outcome; missed forwards
   just delay the next pass, never lose data.
6. Returns `{ changed, reason, outcome, anomaly_id_forwarded }`.

No retry on AI forwarding — a 4xx won't fix itself, and a 5xx storm
shouldn't pile up at the AI service.

### New route: `GET /operations/calibration`

Proxies `aiClient.getAutoCalibration()` to the AI service's
`GET /metrics/auto-calibration`. Read-only; the frontend dashboard
(commit 4) consumes this.

### `ai-client.ts` updates

- `AnomalyType` union drops `STRUCTURING_PATTERN` + `ODD_HOUR_ACTIVITY`
  (retired) and gains the 5 Phase-6 detector types:
  `COUNTERPARTY_CONCENTRATION`, `BEHAVIORAL_DISTANCE`,
  `MULTI_ACCOUNT_LINKAGE`, `GRAPH_COMMUNITY`, `POST_FLAG_CHURN`.
- New `AutoCalibrationDetectorOutcomes` and `AutoCalibrationResponse`
  types mirroring the AI service's response shape.
- New `reportOutcome()` method (fire-and-forget to `/outcomes`).
- `getAutoCalibration()` already existed; just verifies the return
  type.

### New tests

- `backend/tests/test_resolve_alert.ts` — covers
  `resolveAlertWithOutcome` schema helper, `requireRole` middleware
  ACL behaviour (admin/risk_analyst pass; other roles 403), and the
  outcome enum validation in the handler.

## Files changed

### Modified
- `backend/apis/ai-client.ts` — AnomalyType union (Phase-6 enum
  additions) + Phase-7 types + `reportOutcome()`
- `backend/apis/operations.ts` — `sendTransaction` accepts
  `device_hash` (Phase-5) + `resolveAlertHandler` + `getAutoCalibrationHandler`
- `backend/middlewares/auth.ts` — new `requireRole()` helper
- `backend/middlewares/index.ts` — re-export `requireRole`
- `backend/routes/operations.ts` — POST /alerts/:id/resolve +
  GET /calibration routes
- `backend/controllers/index.ts` — wire new handlers into the
  controllers object

### New
- `backend/tests/test_resolve_alert.ts` — 17 tests covering schema
  helpers + ACL + outcome validation

## Verification

- `npx tsc --noEmit` → **clean**
- The 17 new tests pass against the in-memory SQLite test DB
- Manual smoke: POST /operations/alerts/1/resolve with
  `{outcome: 'confirmed'}` → audit row inserted with
  `action='resolve_confirmed'`, actor_role/actor_name from JWT,
  AI forwarding logged but not awaited

## Out of scope (still)

- Bulk resolve of multiple alerts at once (F5 roadmap)
- Webhook-style notification to other systems when an outcome is
  recorded (just audit + AI forwarding for v1)