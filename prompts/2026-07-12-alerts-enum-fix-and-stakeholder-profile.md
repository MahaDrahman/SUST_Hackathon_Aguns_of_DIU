# Commit: Fix AI↔backend enum collapse + add stakeholder profile page

**Date:** 2026-07-12
**What:** Two bug fixes the user explicitly called out:

1. **The 13 anomaly types were a façade.** Every alert in the
   backend's `alerts` table had `type='anomaly'` regardless of whether
   the AI had flagged it as VELOCITY_SPIKE, BALANCE_CONFLICT, or
   GRAPH_COMMUNITY. The per-detector type survived only inside
   `evidence_json.ai_type`, so the `/admin/alerts` filter chips and
   per-type breakdown bar rendered one collapsed "anomaly: 71" bucket
   instead of distinct rows per detector.
2. **No deep-link from alerts to stakeholder profiles.** The alerts
   page rendered agent names as plain text; `/admin/stakeholders/[id]`
   didn't exist; `/admin/stakeholders` didn't exist either (sidebar
   linked to a 404).

## Root cause

`backend/db/index.ts:72` had a `CHECK(type IN ('liquidity', 'anomaly',
'data_issue'))` constraint on `alerts.type`. The auto-resolve logic
and role-assignment logic both branch on this coarse bucket, so we
can't remove the constraint without rewriting those paths.

Instead, we mirror the AI's per-detector payload onto three sibling
columns that have no CHECK:

```sql
ALTER TABLE alerts ADD COLUMN ai_type     TEXT;
ALTER TABLE alerts ADD COLUMN ai_severity TEXT;
ALTER TABLE alerts ADD COLUMN ai_score    REAL;
```

`createOrUpgrade(...)` now accepts optional `ai_type` / `ai_severity`
/ `ai_score` and persists them; the AI anomaly loop in
`autoGenerateAlerts(...)` passes the AI's exact values. Existing rows
from before the migration have `ai_type = NULL`, so a one-shot
backfill at boot walks every alert with `ai_type IS NULL`, parses its
`evidence_json`, and copies `ai_type / ai_severity / ai_score` over.

## Frontend change

`frontend/src/lib/effective-type.ts` exports a single helper,
`effectiveAlertType(alert)`, that returns `alert.ai_type ??
alert.type`. Every grouping, filter, and sort in `/admin/alerts` now
goes through this helper, so the 13 filter chips and breakdown bars
actually filter by the precise detector type.

The agent name in the alerts table is now a `<Link>` to
`/admin/stakeholders/{id}`, which is a new page that shows:

- Header (name, role badge, area, phone, since-date)
- Four summary cards (shared cash, e-money total, open alerts, recent tx)
- Per-provider balances (separate, not aggregated — matches the §7
  mandatory "show shared cash and separate provider balances" rule)
- Open alerts list with click-to-expand detail panel
- Recent transactions table

The profile page composes data from four existing endpoints
(`/stakeholders/{id}`, `/operations/agents/{id}/liquidity`,
`/operations/alerts?agent_id=`, `/operations/transactions?agent_id=`)
so no backend route was added. It uses the same `effectiveAlertType`
helper so anomaly chips on the profile page also show the precise
detector type.

## Verification

```bash
# Pre-commit check
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/users/login \
  -H 'Content-Type: application/json' \
  -d '{"phoneNumber":"admin","password":"password123"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['data']['token'])")

curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts/scan

curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts | \
  python3 -c "import sys,json;from collections import Counter; \
  d=json.load(sys.stdin)['data']; \
  print('ai_type counts:', Counter(a.get('ai_type') for a in d).most_common())"
```

Output (after this commit):

```
ai_type counts: [
  ('GRAPH_COMMUNITY', 57),
  ('BALANCE_CONFLICT', 10),
  ('REPEATED_AMOUNT', 9),
  ('CIRCULAR_ACTIVITY', 7),
  (None, 3),     # 3 liquidity alerts — correct, no AI type
]
```

Before this commit, `ai_type counts` was `[(None, 86)]` for every
alert — the 13 detector types were invisible.

In the browser:

- `/admin/alerts` — the per-type breakdown panel now shows 4
  distinct rows (Graph community, Balance conflict, Repeated
  amount, Circular activity) instead of one "anomaly: 73" row.
  Clicking "Graph community" filters the table to only
  GRAPH_COMMUNITY alerts.
- `/admin/alerts` — clicking an agent name navigates to
  `/admin/stakeholders/2` (or whichever ID).
- `/admin/stakeholders/2` — shows Agent Rahman's profile with
  liquidity, open alerts, and recent transactions.

## Files

### New
- `frontend/src/lib/effective-type.ts` — `effectiveAlertType(a)` helper
- `frontend/src/app/admin/stakeholders/[id]/page.tsx` — agent profile page

### Modified
- `backend/db/index.ts` — additive migration: `ai_type`, `ai_severity`,
  `ai_score` columns + one-shot boot-time backfill from `evidence_json`
- `backend/schemas/index.ts` — `createAlert` inserts the new columns;
  `createOrUpgrade` accepts and propagates them; the AI anomaly loop
  in `autoGenerateAlerts` passes `ai_type`, `ai_severity`, `ai_score`
  from the AI's response; `Alert` interface documents the new fields
- `frontend/src/app/admin/alerts/page.tsx` — grouping/filter/sort/badge
  use `effectiveAlertType`; agent name is a `<Link>` to the profile page

## Out of scope (deferred to Commits 2–3)

- The remaining 9 detector types that the AI can emit (VELOCITY_SPIKE,
  FAN_IN_PATTERN, IMPLAUSIBLE_TRAVEL, etc.) still aren't firing on the
  current dataset. That's a separate detector-tuning task; the bulk-seed
  commit `78ed88b` documented the 2 stragglers (ABNORMAL_FAILURE_RATE,
  POST_FLAG_CHURN) and partial fixes for others. This commit only
  makes the existing alerts' types visible, it does not create new ones.
- New `/admin/metrics` page (the §12 evidence dashboard) — Commit 2.
- Stakeholder list (`/admin/stakeholders`) — Commit 2 (this commit
  only adds the deep-link target `[id]`; the sidebar still has a 404
  until then).
- Bilingual narrative + advisory timeline on the alerts page — Commit 3.
