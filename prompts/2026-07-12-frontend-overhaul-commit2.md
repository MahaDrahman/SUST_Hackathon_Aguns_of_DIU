# Commit: Frontend overhaul — surface metrics, transactions, stakeholders, providers, data quality, scenarios

**Date:** 2026-07-12
**What:** Commit 2 of the frontend overhaul plan. Adds the
infrastructure (locale, charts, Bengali font) and six new admin
pages that close the §7 mandatory + §12 metrics gaps.

## Frontend infrastructure

- **`frontend/src/lib/locale-context.tsx`** — `LocaleProvider` +
  `useLocale()` for EN/BN toggle. Flat dictionary (~40 keys); falls
  back to the key when missing. Persisted to localStorage. Wrapped
  the app via `app/providers.tsx`.
- **`frontend/src/lib/chart-utils.ts`** — Pure-function helpers
  (`barWidths`, `linePath`, `areaPath`, `fmtNumber`, `fmtPct`,
  `PALETTE`, `paletteColor`). No chart library added; everything is
  hand-rendered SVG. Pages compose the helpers inline so no
  abstraction overhead is added per chart.
- **`frontend/src/app/globals.css`** — `[lang="bn"]` font fallback to
  `--font-noto-bn`; shimmer keyframe for loading skeletons.
- **`frontend/src/app/layout.tsx`** — Loads `Inter` (Latin) +
  `Noto Sans Bengali` via `next/font/google`, exposes them as CSS
  variables on `<html>`. The Bengali explanation line in the
  AnomalyDetailPanel (`lang="bn"`) now falls through to a proper
  Bengali font instead of the system default.

- **`frontend/src/lib/api.ts`** — Added `metrics.get()`,
  `narrate(agentId, key, vars)`, `aiAnomalies(agentId)`,
  `aiForecast(agentId)`, `dataQuality()`, plus
  `stakeholdersUpdate(id, body)` and `stakeholdersDelete(id)` for
  the stakeholder CRUD page.

## Six new admin pages

1. **`/admin/metrics`** — the §12 evidence page. Four panels fed by
   one new endpoint:
   - **Alert volume by detector** — horizontal bars sorted by count,
     colored per anomaly type's semantic color.
   - **False-positive rate per detector** — uses
     `latest_outcome = resolve_false_positive` joined via window
     function. Currently 0% everywhere because nobody has resolved an
     alert yet on the seeded dataset.
   - **Explanation coverage** — circular SVG ring at
     `% alerts with non-empty ai_explanation_en`. Currently 100% on
     the seeded dataset.
   - **API latency sample** — p50 / p95 over the last 1000 tx
     (delta between consecutive created_at rows). Caption notes that
     this measures the bulk-seed write rate on a freshly-seeded DB,
     not steady-state inter-write latency.

2. **`/admin/transactions`** — tx browser replacing the previous
   404 link. Filter chips for agent + provider + limit (50/100/250/
   500). Inline pure-SVG area chart of hourly volume over the last
   24h, with cash_in (solid blue) + total (dashed black) lines.

3. **`/admin/stakeholders`** — list of all users across roles, with
   filter chips (one per role). Click a row → `/admin/stakeholders/[id]`
   (the profile page). The "Add stakeholder" inline form posts via
   `api.stakeholders.create` and refreshes. The 13 enumerated roles
   match the `CHECK` constraint in `backend/db/index.ts`.

4. **`/admin/providers`** — card grid. Each card shows display name,
   total e-money (cash_in − cash_out sum), open alert count, tx
   volume (24h and 1h), a tiny per-provider 24h sparkline, and the
   top detector for that provider's alerts.

5. **`/admin/data-quality`** — surfaces the AI's `/data-quality`:
   - **Top banner** when `recommended_confidence_cap === 'LOW'`
     (matches the language the SUST problem statement requires:
     "review with extra caution").
   - **Feed freshness table** — provider / last event / age /
     status badge (green=FRESH, red=STALE, gray=UNKNOWN).
   - **Balance conflicts table** — agent / provider / expected /
     reported / diff%, with the diff% in red when >10%.
   - **AI degraded banner** when the proxy returns AI_DOWN.

6. **`/admin/scenarios`** — 4-card §11 demo walkthrough. Each card
   links to the right page for the matching mandatory scenario
   (Hidden shortage, Liquidity+anomaly, Data inconsistency,
   Coordinated response). Footer notes that every "click to play"
   lands on a real page with real data — nothing staged.

## Sidebar updates

`frontend/src/app/admin/layout.tsx` now has 9 tabs: Dashboard,
Stakeholders, Providers, Transactions, Alerts, Calibration, **Data
quality**, **Metrics**, **Scenarios**.

## Backend addition (small but needed for the metrics page)

- **`backend/schemas/index.ts:getMetrics()`** — one SQL aggregation
  joining `alerts` + `alert_history` (window function for latest
  outcome) + transactions (LAG for inter-tx deltas). Returns a typed
  bundle the frontend consumes in one fetch.
- **`backend/apis/operations.ts:getMetricsHandler`** — thin
  pass-through.
- **`backend/controllers/index.ts`** — wires `getMetrics` into the
  controller map.
- **`backend/routes/operations.ts`** — `GET /metrics` route, public
  like `/calibration` (read-only aggregation, no PII).

The SQL uses a CTE for the latency percentile calculation
(`ORDER BY delta_ms LIMIT 1 OFFSET CAST(COUNT(*) * 0.5 AS INT)`) —
SQLite supports this and the alternative `PERCENTILE_CONT()` does
not. Subqueries are not aggregated directly so the engine doesn't
choke on the "misuse of aggregate" error an earlier draft produced.

## Verification

```bash
# Backend metrics endpoint
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/users/login \
  -H 'Content-Type: application/json' \
  -d '{"phoneNumber":"admin","password":"password123"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['data']['token'])")
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/metrics | python3 -m json.tool | head -30
# Expect: detectorVolume with 5 rows (GRAPH_COMMUNITY=57, BALANCE_CONFLICT=10, …),
# explanationCoverage pct 1.0, latency sample_size ~1000

# Frontend build
cd frontend && npx tsc --noEmit       # exit 0
cd frontend && npx next build         # 17 routes prerendered, exit 0
```

In the browser (http://localhost:3000 after `docker compose up -d`):

- `/admin/metrics` — 4 panels render with the seeded data. The
  latency panel shows a high p50/p95 (because the seed writes 20K
  transactions in tens of seconds — the deltas reflect that, not
  steady-state write latency).
- `/admin/transactions` — 24h sparkline + filterable table.
- `/admin/stakeholders` — full user list, role filter works, "Add
  stakeholder" form submits and refreshes.
- `/admin/providers` — 3 cards (bkash/nagad/rocket per the seed).
- `/admin/data-quality` — AI's freshness + conflict lists. Top
  banner visible when `recommended_confidence_cap === 'LOW'`.
- `/admin/scenarios` — 4 demo cards with deep-links to the right
  pages.

## Files

### New
- `frontend/src/lib/locale-context.tsx` — EN/BN provider + dictionary
- `frontend/src/lib/chart-utils.ts` — pure-SVG chart helpers
- `frontend/src/app/admin/metrics/page.tsx` — §12 evidence page
- `frontend/src/app/admin/transactions/page.tsx` — tx browser + chart
- `frontend/src/app/admin/stakeholders/page.tsx` — user list + CRUD
- `frontend/src/app/admin/providers/page.tsx` — provider card grid
- `frontend/src/app/admin/data-quality/page.tsx` — freshness + conflicts
- `frontend/src/app/admin/scenarios/page.tsx` — §11 demo walkthrough

### Modified
- `frontend/src/app/providers.tsx` — wrap with `LocaleProvider`
- `frontend/src/app/layout.tsx` — add Noto Sans Bengali + Inter via
  `next/font/google`
- `frontend/src/app/globals.css` — Bengali font fallback + shimmer
- `frontend/src/app/admin/layout.tsx` — extend sidebar (3 new links)
- `frontend/src/lib/api.ts` — `metrics.get`, `narrate`, `aiAnomalies`,
  `aiForecast`, `dataQuality`, `stakeholdersUpdate`, `stakeholdersDelete`
- `backend/schemas/index.ts` — new `getMetrics()` helper
- `backend/apis/operations.ts` — wire `getMetricsHandler`
- `backend/controllers/index.ts` — add `getMetrics` to the controller map
- `backend/routes/operations.ts` — `GET /metrics` route

## Out of scope (deferred to Commits 3–4)

- Phase 2 language toggle in `/admin/alerts` (the page reads AI
  bilingual content; the locale provider is wired but the toggle UI
  is Commit 3 work).
- Sidebar order is alphabetical-by-purpose; Commit 3 reorders to
  match the §7 demo flow.
- Commit 3 enhances existing pages (`/admin`, `/admin/alerts`,
  `/simulate/agent`, etc.) with charts and the language toggle.
- Commit 4 writes the frontend README + a final demo doc.
