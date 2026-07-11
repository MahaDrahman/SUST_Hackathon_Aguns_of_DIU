# Commit: Backend — sync Phase-6/7 tables into the shadow DB schema + add migration

**Date:** 2026-07-12
**What:** The backend's `SHADOW_SCHEMA` in `apis/ai-shadow.ts` was
missing the Phase-6 (`behavioral_features`, `regime_log`) and Phase-7
(`anomaly_outcomes`, `active_thresholds`) tables. Plus an additive
migration step so existing `ai_shadow.db` files get the new tables
on the next backend boot.

## What broke

The AI service's `connection.py` had the full schema (transactions,
balances, provider_feeds, alerts, plus behavioral_features,
regime_log, anomaly_outcomes, active_thresholds). The backend's
`SHADOW_SCHEMA` only had the original four. Because the backend is
the one that actually creates and owns the shadow DB file
(`initAiShadow`), the AI service's expanded tables never made it
to disk.

On a fresh volume with the new Docker setup, the calibration
endpoint immediately failed with:

```
sqlite3.OperationalError: no such table: anomaly_outcomes
  at /app/data_access/repository.py:1139 in outcomes_by_detector
  at /app/routers/outcomes.py:116 in get_auto_calibration
```

The AI service's `CREATE TABLE IF NOT EXISTS` is a no-op on an
existing DB, so even adding it to the AI service's schema
wouldn't have helped. The fix has to land in the backend, where
the shadow DB is actually created.

## What landed

### Add the missing tables to `SHADOW_SCHEMA`

`backend/apis/ai-shadow.ts` now declares all four new tables with
their full column lists + indexes:

- `behavioral_features` + `ix_behavioral_agent_provider`
- `regime_log` + `ix_regime_log_agent_provider`
- `anomaly_outcomes` + `ix_outcomes_ai_type` + `ix_outcomes_decided_at`
- `active_thresholds`

The column shapes mirror the AI service's `data_access/connection.py`
schema exactly (verified by comparing both SCHEMA constants).

### Additive migration for existing shadow DBs

After `conn.exec(SHADOW_SCHEMA)` runs in `initAiShadow`, a small
loop issues the same `CREATE TABLE` + `CREATE INDEX` statements
**without** `IF NOT EXISTS`, wrapped in a try/catch that swallows
"already exists" errors. This means:

- A fresh shadow DB: `CREATE IF NOT EXISTS` creates the tables in
  `SHADOW_SCHEMA`, the migration loop's CREATE TABLE errors are
  caught as "already exists".
- An old shadow DB (only the 4 original tables): `CREATE IF NOT
  EXISTS` is a no-op for the missing tables, the migration loop's
  `CREATE TABLE` succeeds for each new table.

Idempotent on every boot. The migration only ever runs once per
table per DB lifetime; subsequent boots just see "already exists"
and skip.

## Verification

After the fix, the shadow DB has all 8 tables:

```
$ docker compose exec backend node -e "
  const Database = require('better-sqlite3');
  const db = new Database('/data/ai_shadow.db', { readonly: true });
  const tables = db.prepare(
    \"SELECT name FROM sqlite_master WHERE type='table' ORDER BY name\"
  ).all();
  console.log('Tables:', tables.map(t => t.name).join(', '));
  db.close();
"
Tables: active_thresholds, alerts, anomaly_outcomes, balances,
        behavioral_features, provider_feeds, regime_log, transactions
```

The AI service's `/metrics/auto-calibration` now returns 200 (was
500 before the fix):

```
$ curl -H "Authorization: Bearer $TOKEN" \
       http://localhost:8000/api/v1/operations/calibration
{"success":true,"data":{
  "outcomes_30d":[],
  "active_thresholds":{},
  "last_recomputed_at":null,
  "auto_tuning_active":false,
  "total_outcomes":0
}}
```

(The empty arrays are expected — no outcomes have been recorded
yet. The dashboard renders the "Auto-tuning inactive — not enough
data" banner until 10 outcomes per detector accumulate.)

## Files changed

- `backend/apis/ai-shadow.ts`:
  - `SHADOW_SCHEMA` extended with the 4 new tables + indexes
  - `initAiShadow()` adds the additive migration loop after the
    initial `conn.exec(SHADOW_SCHEMA)`

## Why this didn't surface in earlier work

The Phase-6 + Phase-7 commits (48a4db3) added the tables to the AI
service's `connection.py` SCHEMA constant, but the backend's
`SHADOW_SCHEMA` is the canonical source for the actual shadow DB
file (the backend is what creates it). The two schema declarations
drifted because nothing in the pipeline checked them against each
other.

A future improvement would be to either:

1. Generate both schema strings from a single source (e.g. have
   the backend read the AI service's `connection.py` SCHEMA at
   build time and emit a `.ts` constant), or
2. Add a CI check that fails if the two schemas diverge.

For the hackathon, this commit closes the gap manually and adds
the migration so existing volumes pick up the fix on next boot.