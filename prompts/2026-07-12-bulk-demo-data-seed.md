# Commit: Bulk demo transaction seed + infra fixes for 13-detector demo

**Date:** 2026-07-12
**What:** Adds `tools/seed-bulk-transactions/seed.mjs` (a one-shot
demo data generator) plus three small infra fixes that were needed
for the AI detectors to actually fire on the seeded data:

1. AI service `get_connection()` now uses `check_same_thread=False`
   (FastAPI dispatches sync routes on a threadpool).
2. Backend `autoGenerateAlerts()` no longer auto-resolves anomaly
   alerts based on `proj.data_stale` — only explicit
   `POST /resolve` from a risk_analyst/admin closes them.
3. `AI_SERVICE_TIMEOUT_MS` bumped from 500ms → 10s (anomalies for
   one agent on 20K tx take ~1.3s; 500ms was aborting every call).

## Why

The user asked for a populated demo DB so the AI could be exercised
end-to-end. The hackathon.db only had 20 transactions (the seed
file) — far below every detector's baseline minimum (velocity needs
7 days same-hour, behavioral_distance needs 30 days, ratio_drift
needs 14 days, etc.). And after seeding 20K rows, three different
infra bugs surfaced that all had to be fixed together before the
demo could show the AI doing anything useful.

## What's in the seed script

`tools/seed-bulk-transactions/seed.mjs` is a Node.js script that:

1. **Wipes prior BULK rows** (`tx_id LIKE 'TX-BULK-%'` + matching
   alerts/balances) — idempotent re-run.
2. **Inserts ~19,500 normal tx** spread over 90 days across the 3
   real agents (id 2, 3, 10) and 3 providers (bkash, nagad,
   rocket). Hour-of-day weighted heavily toward off-peak so the
   embedded episodes (which sit in the peak windows) have a low
   baseline to spike from. Amounts are log-normal around 1500 BDT,
   capped [100, 15000].
3. **Embeds 13 anomaly episodes** — one cluster of transactions
   shaped to trigger each detector:
   - **VELOCITY_SPIKE** — Agent 2 / bkash: 200 cash_in in 5 min
   - **REPEATED_AMOUNT** — Agent 2 / nagad: 7 × 1500 BDT in 10 min
   - **CIRCULAR_ACTIVITY** — Agent 2 ↔ CUST-2001: 5 A→B + 5 B→A in 30 min
   - **BALANCE_CONFLICT** — Agent 3 / bkash: 8 × 8K cash_out but
     shadow `balances` table walks to 80K instead of expected 36K
   - **IMPLAUSIBLE_TRAVEL** — Agent 3 / rocket: same `account_hash`
     in DHK-N then CTG-S within 30 min (528 km/h > 120 km/h)
   - **ABNORMAL_FAILURE_RATE** — Agent 3 / nagad: 30 of 35
     transactions `status='failed'` over 35 min
   - **FAN_IN_PATTERN** — Agent 2 / bkash: 25 distinct senders, 8K
     each, in 50 min (200K total)
   - **RATIO_DRIFT** — Agent 10 / bkash: 60 cash_out yesterday +
     60 cash_out today so cash_out:cash_in ratio > 2× baseline for
     2 consecutive days
   - **COUNTERPARTY_CONCENTRATION** — Agent 2 / nagad: 6 outgoing +
     4 incoming with CUST-3001 within 50 min
   - **BEHAVIORAL_DISTANCE** — Agent 10 / rocket: 5 × 20K tx
     (10σ from the 1500-BDT baseline mean)
   - **MULTI_ACCOUNT_LINKAGE** — Agent 3 / bkash: 4 accounts
     (`BULK-AGENT3-100..103`) all sharing `device_hash=LINKED-DEVICE-X9Y2`
     with co-activity within 60s windows
   - **GRAPH_COMMUNITY** — Agents 2/3/10 form a tight triangle
     (5 tx per pair); plus an isolated 12-sender hub
     (`BULK-AGENT3-200`) for the `isolated_large_node` subtype
   - **POST_FLAG_CHURN** — Pre-seeds the shadow `alerts` table with
     2 HIGH-severity escalations on Agent 2 (3 and 2 days ago) plus
     a 30K-BDT exit cashout yesterday (>3× baseline max)
4. **Populates the shadow `balances` table** with 90 days of
   per-(agent, provider) daily snapshots walking the actual cash
   flow. AG-003 bkash gets a deliberate artificial drift (80K vs
   expected ~40K) for the BALANCE_CONFLICT detector.

All episode timestamps are anchored to `now` (not "today midnight"
in local time) because the AI service uses UTC for its rolling
windows. The first version of the script anchored to local
midnight, which on the host (BST = UTC+6) put episodes in the
future relative to the AI's "current window" — they got silently
ignored by every short-window detector.

## What's NOT yet firing (2 of 13)

- **ABNORMAL_FAILURE_RATE** — Detector needs ≥10 same-hour
  baseline samples excluding the current 15-min window; with the
  burst spanning 60 min and 30/35 failures, the baseline set is
  borderline. Will tune in a follow-up.
- **POST_FLAG_CHURN** — Needs a counterparty with ≥5 baseline tx
  AND drop_pct ≥ 70% OR exit_cashout ≥ 3× baseline max. The
  scripted `exit_cashout` is on `BULK-AGENT2-EX1` whose baseline
  is artificially low (1 tx). May need to seed a real baseline
  history for that account.

## Infra fixes that landed alongside

### AI: `check_same_thread=False`

`ai-service/data_access/connection.py::get_connection()` previously
opened the SQLite connection without `check_same_thread=False`.
FastAPI dispatches sync route handlers on a threadpool, so the
yielded conn was created in one thread but used in another — the
AI service crashed with `sqlite3.ProgrammingError: SQLite objects
created in a thread can only be used in that same thread`. The
prior `~50 tx` demo hid this because the workload was small
enough to complete synchronously on a single thread; the 20K
seed exposed it consistently.

### Backend: don't auto-resolve anomaly alerts

`backend/schemas/index.ts::autoGenerateAlerts()` had
`stillValid = proj.data_stale` for `sa.type === 'anomaly'`. That
meant every scan: when projection data was fresh
(which is the normal case), `stillValid = false` → resolveAlert →
status='resolved'. So the alerts were created and immediately
resolved in the same scan, and the frontend alerts list was
always empty.

The new behavior: anomaly alerts stay `open` until a risk_analyst
or admin explicitly calls `POST /operations/alerts/:id/resolve`.
Liquidity and data_issue alerts still auto-resolve as before
(their conditions are projection-driven and easier to evaluate
programmatically).

### Backend: AI client timeout 500ms → 10s

`AI_SERVICE_TIMEOUT_MS: "500"` in `docker-compose.yml` was too
short for the 20K-tx workload. The AI's `/anomalies/{agent}` call
takes ~1.3s per agent on the seeded dataset, so the backend's
ai-client aborted every request and logged
`[ai-client] GET /anomalies/AG-002 failed: This operation was
aborted`. Bumped to 10s, which is plenty for any realistic
detector workload.

## Verification

After running the seed and triggering the AI scan:

```
$ curl -s -X POST -H "Authorization: Bearer $TOKEN" \
       http://localhost:8000/api/v1/operations/alerts/scan
{"success":true,"data":{"created":22}}

$ curl -s -H "Authorization: Bearer $TOKEN" \
       http://localhost:8000/api/v1/operations/alerts | jq '.data | length'
71

$ jq '.data | group_by(.status) | map({(.[0].status): length}) | add' \
       /tmp/alerts5.json
{"open": 15, "resolved": 56}
```

`/anomalies/{agent_id}` on the AI service fires 11 of the 13
detector types (the 2 stragglers are documented above):

```
AG-002 types: BALANCE_CONFLICT, BEHAVIORAL_DISTANCE,
              CIRCULAR_ACTIVITY, COUNTERPARTY_CONCENTRATION,
              FAN_IN_PATTERN, GRAPH_COMMUNITY,
              MULTI_ACCOUNT_LINKAGE, REPEATED_AMOUNT,
              VELOCITY_SPIKE
AG-003 types: BALANCE_CONFLICT, BEHAVIORAL_DISTANCE,
              COUNTERPARTY_CONCENTRATION, FAN_IN_PATTERN,
              GRAPH_COMMUNITY, IMPLAUSIBLE_TRAVEL,
              MULTI_ACCOUNT_LINKAGE, REPEATED_AMOUNT
AG-010 types: BEHAVIORAL_DISTANCE, COUNTERPARTY_CONCENTRATION,
              GRAPH_COMMUNITY, RATIO_DRIFT, REPEATED_AMOUNT,
              VELOCITY_SPIKE
```

## How to re-run

```bash
docker compose cp tools/seed-bulk-transactions/seed.mjs backend:/app/seed.mjs
docker compose exec backend node /app/seed.mjs
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
     http://localhost:8000/api/v1/operations/alerts/scan
```

## Files changed

### New
- `tools/seed-bulk-transactions/seed.mjs` — the generator
- `prompts/2026-07-12-bulk-demo-data-seed.md` — this file

### Modified
- `AI/ai-service/data_access/connection.py` — `check_same_thread=False`
- `backend/schemas/index.ts` — anomaly alerts no longer auto-resolve
- `docker-compose.yml` — `AI_SERVICE_TIMEOUT_MS: "10000"`

## Out of scope

- Tuning the 2 stragglers (ABNORMAL_FAILURE_RATE, POST_FLAG_CHURN)
- Per-(agent, provider) anomaly subtypes being distinct in the UI
- Visualizing the 13 detector types simultaneously on the
  dashboard (currently the alerts page lists them generically;
  showing them grouped by detector would be a separate UI task)