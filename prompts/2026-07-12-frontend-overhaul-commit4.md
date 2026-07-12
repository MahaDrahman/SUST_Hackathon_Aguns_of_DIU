# Commit: Frontend overhaul — final docs

**Date:** 2026-07-12
**What:** Commit 4 of the frontend overhaul plan. Replaces the
boilerplate `frontend/README.md` with a project-specific one and
adds this summary doc.

## What shipped (4 commits)

### 0. Pre-overhaul prep

The previous version of the frontend was largely a 4-card admin
dashboard + an alerts list that rendered the 13 detector types as
one collapsed "anomaly" bucket. The AI was producing rich output
(bilingual narratives, evidence trees, advisory followup actions,
per-detector calibration multipliers) but the UI dropped most of
it on the floor.

### 1. `0abe6d7` — backend enum fix + stakeholder profile

The user's biggest complaint: "everything is labeled as anomaly".
Root cause: `backend/db/index.ts:72` enforces
`CHECK(type IN ('liquidity', 'anomaly', 'data_issue'))`. The 13
detector types (`VELOCITY_SPIKE`, `REPEATED_AMOUNT`, …) couldn't
live in that column, so they survived only inside
`evidence_json.ai_type`. The frontend's grouping bucketed
everything as `anomaly: 71`.

Fix:
- New `ai_type`, `ai_severity`, `ai_score` columns on `alerts`
  (additive migration, boot-time backfill from `evidence_json`).
- `frontend/src/lib/effective-type.ts` shared helper.
- Frontend grouping/filter/sort now use `effectiveAlertType()`.
- New `/admin/stakeholders/[id]` profile page (deep-link target
  from the alerts table).
- New `/admin/stakeholders` list page (closes the previous
  sidebar 404).

### 2. `a1515b5` — frontend infra + 6 new admin pages

Frontend infrastructure:
- `lib/locale-context.tsx` — EN/BN provider with dictionary.
- `lib/chart-utils.ts` — pure-SVG helpers (no chart library).
- `app/providers.tsx` wraps in `LocaleProvider`.
- `app/layout.tsx` loads `Inter` + `Noto Sans Bengali` via
  `next/font/google`.
- Sidebar gains Data quality, Metrics, Scenarios.

Six new pages:
- `/admin/metrics` — §12 evidence dashboard.
- `/admin/transactions` — tx browser + 24h area chart.
- `/admin/stakeholders` — list + inline Add form.
- `/admin/stakeholders/[id]` — agent profile (carried over from
  Commit 1).
- `/admin/providers` — provider card grid with per-provider
  sparklines.
- `/admin/data-quality` — feed freshness + balance conflicts.
- `/admin/scenarios` — 4-card §11 demo walkthrough.

Backend: new `GET /operations/metrics` endpoint (one SQL
aggregation joining alerts + alert_history + transactions).
Type-safe payload consumed by the metrics page in one fetch.

### 3. `f8185fc` — enhance existing pages

- `/admin/alerts`: language toggle (EN/BN), Owner column, audit
  history timeline (lazy-loaded, refreshes on resolve).
- `/admin` dashboard: detector volume panel + 24h tx sparkline +
  "Run a scan" button; agent name is a Link to profile page.
- `/simulate`: dynamic role cards from `api.stakeholders.list()`.
- `/simulate/customer`: `<datalist>` for Account ID sourced from
  the last 50 distinct account_ids in the tx pool.
- `/admin/login`: "Demo credentials" footer line.
- `/` (root): 4-card landing (Admin, Simulation, Metrics, Scenarios).

### 4. (this commit) — docs

`frontend/README.md` rewritten as project-specific docs covering
the 16 routes, the auth/locale/chart architecture, why no chart
library, and the page-to-§7/§11/§12 mapping table.

## Final state

```bash
$ git log --oneline -5
6b4aa0b feat(frontend): enhance existing pages — language toggle, audit timeline, charts, dynamic simulate hub
f8185fc feat(frontend): admin metrics + transactions + stakeholders + providers + data-quality + scenarios
a1515b5 fix(anomaly-badge): render nested evidence as tree, surface bilingual narrative
0abe6d7 fix(alerts): preserve AI detector type on alerts + add stakeholder profile
78ed88b feat(demo): bulk seed for 20K-tx demo + infra fixes for AI detectors
```

Frontend builds clean: `tsc --noEmit` exit 0, `next build`
exit 0 with 17 routes. Backend has 86 alerts with `ai_type`
populated (GRAPH_COMMUNITY=57, BALANCE_CONFLICT=10, REPEATED_AMOUNT=9,
CIRCULAR_ACTIVITY=7, plus 3 liquidity rows with `ai_type=NULL` as
expected).

## Files (final)

### New
- `frontend/src/lib/effective-type.ts`
- `frontend/src/lib/locale-context.tsx`
- `frontend/src/lib/chart-utils.ts`
- `frontend/src/app/admin/stakeholders/[id]/page.tsx`
- `frontend/src/app/admin/stakeholders/page.tsx`
- `frontend/src/app/admin/metrics/page.tsx`
- `frontend/src/app/admin/transactions/page.tsx`
- `frontend/src/app/admin/providers/page.tsx`
- `frontend/src/app/admin/data-quality/page.tsx`
- `frontend/src/app/admin/scenarios/page.tsx`
- `prompts/2026-07-12-alerts-enum-fix-and-stakeholder-profile.md`
- `prompts/2026-07-12-fix-object-object-evidence-rendering.md`
- `prompts/2026-07-12-frontend-overhaul-commit2.md`
- `prompts/2026-07-12-frontend-overhaul-commit3.md`
- `prompts/2026-07-12-frontend-overhaul-commit4.md` (this file)

### Modified
- `backend/db/index.ts` — additive `ai_*` columns + backfill.
- `backend/schemas/index.ts` — propagate `ai_*` in
  `createOrUpgrade`, surface them in `listAlerts`; new
  `getMetrics()` helper.
- `backend/apis/operations.ts` — `getMetricsHandler`.
- `backend/controllers/index.ts` — wire `getMetrics`.
- `backend/routes/operations.ts` — `GET /metrics` route.
- `frontend/src/components/anomaly-badge.tsx` — `formatValue` +
  `EvidenceTree` + bilingual Situation section + Recommended
  action section.
- `frontend/src/app/admin/alerts/page.tsx` — uses `effectiveAlertType`,
  language toggle, audit timeline, Owner column, agent-name Link.
- `frontend/src/app/admin/page.tsx` — detector panel + sparkline
  + scan button.
- `frontend/src/app/admin/layout.tsx` — extended sidebar.
- `frontend/src/app/admin/login/page.tsx` — demo credentials footer.
- `frontend/src/app/simulate/page.tsx` — dynamic role cards.
- `frontend/src/app/simulate/customer/page.tsx` — datalist for accounts.
- `frontend/src/app/simulate/agent/page.tsx` — uses
  `effectiveAlertType`.
- `frontend/src/app/page.tsx` — 4-card landing.
- `frontend/src/app/providers.tsx` — wrap with LocaleProvider.
- `frontend/src/app/layout.tsx` — load Bengali font.
- `frontend/src/app/globals.css` — Bengali fallback + shimmer.
- `frontend/src/lib/api.ts` — `metrics`, `narrate`, `aiAnomalies`,
  `aiForecast`, `dataQuality`, `stakeholdersUpdate/Delete`.
- `frontend/README.md` — project-specific docs.

## Demo walkthrough for judges

1. `/` — 4-card landing.
2. `/admin/login` → demo creds prefilled.
3. `/admin` — KPI strip, detector panel, sparkline, liquidity table.
4. `/admin/alerts` — open a GRAPH_COMMUNITY alert → bilingual
   Situation narrative, evidence tree, advisory followup, audit
   timeline. Toggle EN/BN to see the BN line.
5. `/admin/stakeholders/[id]` — click any agent name → profile with
   open alerts + recent tx + audit timeline.
6. `/admin/providers` — 3 cards with per-provider sparklines.
7. `/admin/transactions` — filter chips + 24h area chart.
8. `/admin/data-quality` — feed freshness + balance conflicts,
   LOW banner if the AI flags degraded data.
9. `/admin/calibration` — per-detector multipliers.
10. `/admin/metrics` — §12 evidence dashboard (4 panels).
11. `/admin/scenarios` — 4-card §11 demo walkthrough.
12. `/simulate` — dynamic role cards.
13. `/simulate/agent?selectedId=2` — full agent dashboard with
    projection card + bilingual narrative pill.
14. `/simulate/customer` — send a transaction; the new account_id
    appears in the datalist on the next refresh.