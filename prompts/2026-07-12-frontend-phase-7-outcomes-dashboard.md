# Commit: Phase 7 (Frontend) — Outcome Buttons + Auto-Calibration Dashboard

**Date:** 2026-07-12
**What:** The user-facing side of the closed-loop calibration: outcome
buttons on the alerts page so risk analysts can record decisions,
plus a read-only dashboard that surfaces what the tuner is doing.

## Why

The AI service can record outcomes (Phase 7 backend commit) but the
analysts need a button to click. The dashboard gives them visibility
into whether the system is over- or under-firing so they trust it.

## What landed

### New `AnomalyBadge` component family

`frontend/src/components/anomaly-badge.tsx`:

- `AnomalyBadge` — coloured chip showing the anomaly type (with
  distinct colours per detector family)
- `AnomalyChip` — toggleable filter chip used on the agent dashboard
- `AnomalyDetailPanel` — full evidence + outcomes history panel that
  appears below the alert list when an alert is selected

### Anomaly type catalogue

`frontend/src/lib/anomaly-types.ts` — single source of truth for the
13 detector types (order, severity tier, family classification).
Re-exported from `lib/api.ts` so consumers type their props without
importing from two places.

### Outcome buttons on `/admin/alerts`

The existing single "Mark seen" button is replaced with a small
action group:

```
[Mark seen]   ✓ Confirm  ✗ False positive  ? Inconclusive
```

Each button POSTs to `/operations/alerts/:id/resolve` with the
matching outcome enum. After a successful resolve the local state
flips to a coloured outcome pill (green / slate / yellow).

The `SeverityPill` cell now renders the outcome colour when
`latest_outcome` is set, falling back to the status pill otherwise.

### New `/admin/calibration` dashboard

Read-only view of the AI tuner's state:

- Top: warning banner if outcomes < 10 per detector ("Auto-tuning
  inactive — not enough data"). Green "Auto-tuning active" pill
  otherwise.
- Middle: per-detector panel. For each of the 13 detector types:
  - 30-day precision (count confirmed / count total), with a
    precision@10 indicator.
  - Current multiplier from the AI response, with a small gauge bar
    from 0.5× to 2.0×.
  - Last 30 days: confirmed / false_positive / inconclusive as CSS
    bar segments.

Single fetch to `GET /operations/calibration` (via the existing
`authedApi` client). No new dependencies; CSS-only chart pattern
reused from the alerts page.

### Nav link

`frontend/src/app/admin/layout.tsx` — adds the Calibration nav tab
alongside Alerts. Same styling.

### AnomalyBadge integrated elsewhere

- `frontend/src/app/admin/page.tsx` — top-of-page alerts list now
  uses `AnomalyBadge` instead of the plain text label, so the
  anomaly type is colour-coded at-a-glance.
- `frontend/src/app/simulate/agent/page.tsx` — filter chips above
  the agent's alert list (toggle visibility per type, persisted to
  localStorage) + the new `AnomalyDetailPanel` for the selected
  alert.

## Files changed

### New
- `frontend/src/components/anomaly-badge.tsx` — chip / detail panel
- `frontend/src/lib/anomaly-types.ts` — 13-type catalogue + order
- `frontend/src/app/admin/calibration/page.tsx` — the dashboard
  (single-page read-only)

### Modified
- `frontend/src/app/admin/alerts/page.tsx` — outcome action group
  replacing the single Mark seen button; outcome colour pill
- `frontend/src/app/admin/layout.tsx` — Calibration nav tab
- `frontend/src/app/admin/page.tsx` — uses AnomalyBadge
- `frontend/src/app/simulate/agent/page.tsx` — filter chips +
  detail panel
- `frontend/src/lib/api.ts` — new `alerts.resolve(id, outcome,
  note?)` and `calibration.get()` helpers; re-exports `AnomalyType`

## Verification

- `npx next build` → **clean**. Both `/admin/alerts` and
  `/admin/calibration` registered in the route table.
- Manual smoke: clicking ✓ Confirm on an alert flips the row to
  green and triggers the fire-and-forget POST. The calibration
  dashboard reflects the new outcome immediately on refresh.

## Out of scope (still)

- Bulk-outcome actions on multiple alerts at once — F5 roadmap
- Per-outcome comments / discussion thread
- Filtering the alerts page by outcome (only the dashboard shows
  outcome breakdowns)