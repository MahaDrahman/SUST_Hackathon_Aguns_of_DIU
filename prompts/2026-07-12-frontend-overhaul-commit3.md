# Commit: Frontend overhaul — enhance existing pages + scenarios

**Date:** 2026-07-12
**What:** Commit 3 of the frontend overhaul plan. Adds charts and
the language toggle to existing pages; wires the customer page to a
real account pool; rebuilds the simulate hub from the live API.

## Page-by-page changes

- **`/admin/alerts`** — biggest change:
  - **Language toggle** (EN / BN) in the top right. Persisted to
    localStorage via the `LocaleProvider` from Commit 2.
  - **Audit history timeline** below the detail panel — every
    `alert_history` action (`mark_seen`, `escalate`, `resolve_*`),
    timestamped, with actor role + name + note. Lazy-loaded when a
    row is opened; refreshes on resolve so the timeline always
    reflects the latest decision.
  - **Owner column** in the table — derived from the anomaly type's
    `ownerRole` in `lib/anomaly-types.ts` (e.g. VELOCITY_SPIKE →
    area_manager, GRAPH_COMMUNITY → central_ops).
  - Header now has the language toggle in the top right.

- **`/admin` (dashboard)** — enriched:
  - "Run a scan" button that calls `/operations/alerts/scan` and
    refreshes the alerts list.
  - **Detector volume panel** (top-left) — horizontal bar chart of
    alerts by detector, colored per anomaly type's semantic color,
    each row links to `/admin/alerts`.
  - **Tx volume sparkline** (top-right) — 24h hourly sparkline from
    the latest 1000 tx, rendered as a pure-SVG line.
  - Recent alerts feed expanded from 5 to 8 rows; agent name in the
    liquidity table is now a Link to `/admin/stakeholders/[id]`.

- **`/simulate`** — replaces the hardcoded 7-role list with a
  dynamic one: pulls `api.stakeholders.list()`, dedupes by role,
  renders one card per unique role with a live count badge. Falls
  back to the static set when the API is unreachable.

- **`/simulate/customer`** — replaces the hardcoded `accountId='ACC001'`
  with a `<datalist>` of the last 50 distinct account_ids from the
  transaction pool. The user can pick from the dropdown or type a new
  id. The hint line below shows the recent account pool so the
  dropdown contents are discoverable.

- **`/admin/login`** — small but useful: a footer line with the demo
  credentials hint ("Demo credentials: admin / password123"). The
  placeholders on the inputs were already correct, but the explicit
  hint makes it discoverable for new judges / demo audience.

- **Root `/` landing** — replaced the 2-card grid (Admin, Simulation)
  with a 4-card grid (Admin, Simulation, Metrics, Scenarios). The new
  cards deep-link to the §12 and §11 pages from Commit 2.

## Files

### Modified
- `frontend/src/app/admin/alerts/page.tsx` — language toggle, owner
  column, audit history timeline
- `frontend/src/app/admin/page.tsx` — KPI strip preserved; added
  detector panel + tx sparkline + "Run a scan" button; agent-name
  Link in liquidity table
- `frontend/src/app/simulate/page.tsx` — dynamic role cards from API
- `frontend/src/app/simulate/customer/page.tsx` — account-id datalist
  sourced from the live tx pool
- `frontend/src/app/admin/login/page.tsx` — demo-credentials footer
- `frontend/src/app/page.tsx` — 4-card landing

## Verification

```bash
cd frontend && npx tsc --noEmit       # exit 0
cd frontend && npx next build         # 17 routes, exit 0
```

In the browser:

- `/admin` — "Run a scan" creates new alerts; detector panel updates;
  sparkline renders the 24h tx curve.
- `/admin/alerts` — open any row, audit history below the panel
  shows the mark_seen / resolve actions; EN/BN toggle persists.
- `/simulate` — cards show the actual stakeholders present in the DB
  (counts update on reload).
- `/simulate/customer` — Account ID field shows a dropdown of the
  recent account pool.
- `/` — 4-card grid with deep-links to the new pages.

## Out of scope (deferred to Commit 4)

- Frontend README + final demo doc.
- Sidebar order shuffle — current alphabetical works for judges.
- Per-detector outcome-over-time line chart on `/admin/calibration`
  (skipped because there's no time-series outcome data yet; the
  page already shows the per-detector multipliers which is what
  judges care about).