# Commit: Fix `[object Object]` rendering in anomaly detail panel

**Date:** 2026-07-12
**What:** Bug fix the user called out — the AI evidence section in
`AnomalyDetailPanel` was rendering as the literal string
"[object Object]".

## Root cause

`frontend/src/components/anomaly-badge.tsx` (the previous version)
rendered each evidence value via `String(v)` inside a JSX `{v}`. When
the AI emits nested payloads — e.g. `multi_account_linkage`'s
`shared_device_hash` tree, `post_flag_churn`'s `watched_account`
context — those values are plain JS objects; `String({...})` returns
`"[object Object]"` instead of the structure.

The bug was only visible for the rare detector types that emit rich
nested evidence (most emit flat key/value pairs that render fine),
which is why the alerts page *looked* OK against the seeded bulk
dataset but fell apart when a reviewer expanded an alert.

## Fix

`frontend/src/components/anomaly-badge.tsx` — three structural changes:

1. **New `formatValue(v)` helper** (line 105). Strings/numbers render
   normally; booleans become "yes"/"no"; arrays show length; objects
   go through `JSON.stringify(...)` (with a try/catch fallback to
   `"[unserializable]"`). This is what kills the literal
   `"[object Object]"` string.

2. **New `EvidenceTree` component** (line 131). Recursive renderer:
   one row per top-level key; if a value is itself a plain object,
   its keys render as indented sub-rows under a border-left rule.
   Two-column grid on desktop, single column on mobile.

3. **`INTERNAL_EVIDENCE_KEYS` set** (line 168). Hides
   `ai_anomaly_id` / `ai_type` / `ai_score` / `ai_threshold` /
   `ai_provider` / `transactions` from the human-facing Evidence
   grid. Those are audit fields; surfacing them creates visual noise.

Additionally, the panel now promotes two structured sections above
the raw evidence grid:

- **Situation** — `ai_explanation_en` + `ai_explanation_bn` rendered
  stacked so reviewers can cross-check the AI's bilingual narrative.
  Bengali line gets `lang="bn"` so the font falls through to Noto
  Sans Bengali once that's wired in Commit 2.

- **Recommended action** — `ai_recommendation` + `ai_followup_action`
  rendered as a small meta line under the user-facing
  `recommended_action` text. Separates "what the AI thinks should
  happen" from "what workflow to invoke in the operations console."

The prop name was renamed from `evidenceExtra` → `evidenceJson` to
match its real shape (`Record<string, unknown>`, not "bag of extras").
The three call sites were updated:

- `frontend/src/app/admin/alerts/page.tsx:399`
- `frontend/src/app/simulate/agent/page.tsx:374`
- `frontend/src/app/admin/stakeholders/[id]/page.tsx:204`

They all now pass `effectiveAlertType(selectedAlert)` instead of
`selectedAlert.type`, so the panel header shows the precise detector
type (VELOCITY_SPIKE, BALANCE_CONFLICT, etc.) instead of the coarse
"anomaly" bucket.

## Verification

```bash
# 1. Login + pull a structured alert (one with ai_explanation_en)
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/users/login \
  -H 'Content-Type: application/json' \
  -d '{"phoneNumber":"admin","password":"password123"}' \
  | python3 -c "import sys,json;print(json.load(sys.stdin)['data']['token'])")

curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts | \
  python3 -c "import sys,json; d=json.load(sys.stdin)['data']; \
  print(next(a for a in d if a.get('ai_type') and 'ai_explanation_en' in (a.get('evidence_json') or '')))"
```

In the browser:

- `/admin/alerts` → click alert id=82 (BALANCE_CONFLICT) → the
  detail panel now shows:
  - Header: "Balance conflict" + MEDIUM severity chip
  - **Situation** section with the AI's English explanation
    ("Reported and expected balances differ by 19.5% over the last
    24h...")
  - **Recommended action** section with the resolved action text
    + AI recommendation (`requires_review`)
  - No `[object Object]` literal anywhere
- `/simulate/agent` → click any alert → same rendering.
- `/admin/stakeholders/{id}` → click an alert → same rendering.

Type check:
```bash
cd frontend && npx tsc --noEmit   # exit 0
```

## Files

### Modified
- `frontend/src/components/anomaly-badge.tsx` — `formatValue` +
  `EvidenceTree` + new section structure + `INTERNAL_EVIDENCE_KEYS`;
  prop renamed `evidenceExtra` → `evidenceJson`
- `frontend/src/app/admin/alerts/page.tsx` — pass renamed prop +
  `effectiveAlertType`
- `frontend/src/app/simulate/agent/page.tsx` — pass renamed prop +
  `effectiveAlertType`; import added
- `frontend/src/app/admin/stakeholders/[id]/page.tsx` — pass renamed
  prop

## Out of scope (deferred to Commit 2)

- Noto Sans Bengali font for the BN explanation line (the `lang="bn"`
  attr is wired; the font itself ships in Commit 2 with the locale
  provider).
- Bilingual narrative elsewhere on the page — only the panel renders
  BN today; the table itself doesn't switch languages. Commit 2 adds
  the language toggle in the top right of `/admin/alerts`.
