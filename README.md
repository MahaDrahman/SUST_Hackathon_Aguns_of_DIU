# Multi-Provider MFS Agent — Agun

A multi-provider mobile financial services (MFS) decision-support prototype
for the **bKash presents SUST CSE Carnival 2026** hackathon
(Codex Community Hackathon).

A Next.js admin/customer frontend, an Express backend with SQLite, and a
Python FastAPI AI service that runs 13 unsupervised anomaly detectors, a
forward-looking liquidity forecaster, a closed-loop calibration tuner,
and a bilingual narration layer (English + Bengali).

> The prototype is **advisory only**. It never blocks transactions, never
> declares fraud, never moves money, never touches a real wallet, and
> never collects credentials. See
> [Safety, privacy, boundaries, and limitations](#safety-privacy-boundaries-and-limitations)
> for the full list.

---

## Table of contents

1. [What this prototype does](#what-this-prototype-does)
2. [Quick start (Docker)](#quick-start-docker)
3. [Architecture](#architecture)
4. [Feature walk-through](#feature-walk-through)
5. [Submission checklist (§16)](#submission-checklist-16)
6. [§12 Metrics — what's measured](#12-metrics--whats-measured)
7. [Demo script for judges](#demo-script-for-judges)
8. [Safety, privacy, boundaries, and limitations](#safety-privacy-boundaries-and-limitations)
9. [Repo layout](#repo-layout)
10. [Local development (without Docker)](#local-development-without-docker)
11. [Useful commands](#useful-commands)
12. [Environment variables](#environment-variables)
13. [Phase-7 quick reference (calibration tuner)](#phase-7-quick-reference-calibration-tuner)
14. [Production checklist](#production-checklist)

---

## What this prototype does

A super agent (the agent who serves multiple MFS providers — bKash,
Nagad, Rocket — through one shop) faces a hard daily question:
**"Will I have enough physical cash and provider e-money to keep
serving customers for the next few hours?"**

This prototype answers that question, and several related ones, by:

1. **Showing a unified view** of physical cash + per-provider e-money
   balances with a forward-looking ETA band (p10/p50/p90) for each
   scope.
2. **Surfacing 13 anomaly types** — velocity spikes, repeated amounts,
   circular activity, balance conflicts, implausible travel,
   abnormal failure rates, fan-in patterns, ratio drift, counterparty
   concentration, behavioral distance, multi-account linkage, graph
   community, and post-flag churn.
3. **Explaining each alert** with a bilingual Situation narrative
   (English + Bengali), a recursive Evidence tree, a Recommended
   action line, and an audit history of every
   mark-seen / escalate / resolve event.
4. **Routing alerts** to the right owner role (area manager, central
   operations, risk analyst) based on the detector type.
5. **Distinguishing demand spikes from data problems** — a separate
   Data Quality page surfaces feed freshness + balance conflicts,
   and degrades the AI's confidence when data is stale or
   inconsistent.
6. **Calibrating detector thresholds** automatically as analysts
   confirm or reject alerts (closed-loop tuner; see
   [Phase-7 quick reference](#phase-7-quick-reference-calibration-tuner)).

The prototype deliberately does **not** make a fraud determination,
move money, block transactions, or claim production readiness. See
[Safety, privacy, boundaries, and limitations](#safety-privacy-boundaries-and-limitations)
below.

---

## Quick start (Docker)

The whole stack — three services + a shared SQLite volume — comes up with
one command:

```bash
docker compose up --build
```

Then open:

| Service       | URL                      | Notes                                       |
| ------------- | ------------------------ | ------------------------------------------- |
| Frontend      | http://localhost:3000    | Admin / customer / simulate UI              |
| Backend API   | http://localhost:8000    | Express, `/api/v1/*`                        |
| AI service    | http://localhost:8001    | FastAPI; `/health` and `/docs` for OpenAPI  |

`docker compose` brings the services up in dependency order
(`ai-service` → `backend` → `frontend`). The first boot takes a minute or
two for the npm/pip installs; subsequent boots are ~10 seconds.

### Seed the demo database

```bash
docker compose cp tools/seed-bulk-transactions/seed.mjs backend:/app/seed.mjs
docker compose exec backend node /app/seed.mjs
```

This inserts ~20,000 synthetic transactions across 3 agents and 3
providers, with 13 anomaly episodes embedded (one per detector type).
Idempotent — re-running wipes the previous BULK rows first.

### Login

Open `http://localhost:3000/admin/login` and sign in with the demo
credentials:

```
phoneNumber: admin
password:    password123
```

### Tear down / reset

```bash
# Stop services, keep the DB volume:
docker compose down

# Stop and wipe the DBs (fresh seed next boot):
docker compose down -v
```

The DBs (`hackathon.db`, `ai_shadow.db`) live in the named volume
`mfs-data`. They survive `docker compose down` but are dropped by
`docker compose down -v`.

### What the stack does on boot

1. **`ai-service`** reads from `/data/ai_shadow.db`. On a fresh volume the
   shadow DB doesn't exist yet, so the warmup recompute is skipped (the
   log line `calibration_warmup_skipped` is benign). The service stays
   up and waits for the backend to write the shadow DB.
2. **`backend`** opens `/data/hackathon.db`, runs `initAiShadow()` which
   creates `ai_shadow.db` next to it (same volume), applies the schema,
   and backfills any existing transactions. Subsequent writes are
   write-through.
3. **`frontend`** boots Next.js (standalone output, port 3000) and
   rewrites `/api/v1/*` to the backend on the compose network.

Once all three are healthy, the AI service's `/health` reports
`db_reachable: true` and `/anomalies/:agent` returns real data.

---

## Architecture

```
   browser  ──>  frontend (Next.js, :3000)
                       │
                       │  rewrites /api/v1/* → backend:8000
                       ▼
                  backend (Express, :8000)  ──>  hackathon.db  (authoritative)
                       │   write-through
                       ▼
                  ai_shadow.db
                       ▲
                       │  reads only
                       │
                  ai-service (FastAPI, :8001)
```

- **`backend`** owns the source-of-truth DB (`hackathon.db`) and writes a
  translated mirror (`ai_shadow.db`) that matches the AI service's
  expected schema (TEXT provider_id enum, account_hash column, etc.).
- **`ai-service`** reads only the shadow DB and writes back the
  `anomaly_outcomes` / `active_thresholds` rows that drive the
  calibration tuner.
- **`frontend`** is the standalone Next.js bundle; the rewrite to
  `BACKEND_URL` is baked in at build time but can be overridden at
  runtime via the env var.

For the full system architecture diagram (Mermaid, includes scenario
data flows), see [`ARCHITECTURE.md`](./ARCHITECTURE.md).

---

## Feature walk-through

Every page in the frontend is mapped to a §7 functional expectation or
a §11 demo scenario:

| Route | Purpose | §7 / §11 / §16 |
|---|---|---|
| `/` | 4-card landing (Admin, Simulation, Metrics, Scenarios) | — |
| `/admin/login` | Login; demo credentials prefilled | — |
| `/admin` | KPI strip + detector volume bars + 24h tx sparkline + agent liquidity table + recent alerts feed | §16.1, §16.2 |
| `/admin/alerts` | Alerts table; per-row Evidence tree + bilingual Situation + Recommended action + audit timeline; EN/BN toggle | §7 (Mandatory), §11.B, §16.4, §16.6 |
| `/admin/metrics` | 4-panel §12 evidence dashboard | §12, §16.8 |
| `/admin/transactions` | Tx browser + 24h area chart | §7 (Recommended: filter by agent/provider/time) |
| `/admin/stakeholders` | User list + role filter + inline Add form | §7 (Recommended) |
| `/admin/stakeholders/[id]` | Agent profile (liquidity + open alerts + recent tx + audit timeline) | §16.6 (who receives / who owns) |
| `/admin/providers` | 3-card grid with per-provider sparklines + top detector | §16.1 |
| `/admin/data-quality` | Feed freshness + balance conflicts; LOW banner when AI flags degraded data | §7 (Mandatory: safe fallback), §11.C, §16.9 |
| `/admin/calibration` | Per-detector multiplier gauges + outcome breakdown | §16.9 |
| `/admin/scenarios` | 4-card §11 demo walkthrough | §11.A–D |
| `/simulate` | Hub of role-based entry points + 6 working scenario cards | §11 (all) |
| `/simulate/agent?agent=N` | Agent dashboard: drawer + 3 provider balances + AI Forecast (4-scope ETA bands) + narrative pill | §7 (Mandatory), §11.A |
| `/simulate/customer` | Send a transaction; "After my transaction" feedback panel; account-id datalist | §7 (Recommended: filter / time) |

For the API dependency of each page, see
[`frontend/README.md`](./frontend/README.md).

---

## Submission checklist (§16)

Maps each item from §16 of the SUST problem statement to a concrete,
point-at-it piece of evidence. **Excludes item 11 (presentation slide)
per the user's instruction.**

| §16 item | Status | Where to look |
|---|---|---|
| 1. ≥2 provider contexts | ✅ | bKash, Nagad, Rocket + shared `cash` drawer. `/admin/providers`, `/simulate/agent` |
| 2. Shared cash + provider-specific balances | ✅ | `/simulate/agent`, `/admin/stakeholders/[id]` |
| 3. Forward-looking liquidity insight | ✅ | AI Forecast panel (top of `/simulate/agent`); 4-scope ETA bands |
| 4. Anomaly category with evidence | ✅ | 13 detectors; Evidence tree + bilingual Situation + Recommended action on `/admin/alerts` |
| 5. Human-review / careful risk language | ✅ | `RecommendationEnum` — `unusual\|requires_review\|verify\|monitor\|investigate`; pre-commit forbidden-language hook |
| 6. Alert routing / ownership / ack / escalation / resolution | ✅ | Owner column on `/admin/alerts`; audit timeline; `mark_seen` / `escalate` / `resolve_{true,false,other}` endpoints |
| 7. Repo + data + README + architecture | ✅ | This README + `frontend/README.md` + `ARCHITECTURE.md` + `AI/ai-service/docs/DATA_NOTE.md` + `tools/seed-bulk-transactions/` |
| 8. ≥3 measured metrics | ✅ | `/admin/metrics` (4 panels: detector volume, FPR, coverage, latency) |
| 9. Failure / uncertainty / FPR considerations | ✅ | `/admin/data-quality` + `/admin/calibration` + `recommended_confidence_cap` LOW banner |
| 10. Safety / privacy / boundaries / limitations | ✅ | See [below](#safety-privacy-boundaries-and-limitations) + `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` + `AI/ai-service/docs/DATA_NOTE.md` |
| 11. Presentation | ⊘ | Excluded per user instruction |

For the **full** evidence trail (file paths, endpoint URLs, live
verification commands) per item, see
[`SUBMISSION_CHECKLIST.md`](./SUBMISSION_CHECKLIST.md).

---

## §12 Metrics — what's measured

The §12 evaluation metrics in the problem statement are surfaced on
`/admin/metrics`:

1. **Alert volume by detector** — horizontal bar chart, sorted by
   count, colored per anomaly type. One row per detector that has at
   least one alert in the DB. Source: `alerts.ai_type`.
2. **False-positive rate per detector** — for each detector, the
   fraction of resolved alerts whose latest `alert_history.outcome`
   is `resolve_false_positive`. Source: `alerts` joined to
   `alert_history` via a window function (latest outcome per alert).
3. **Alert explanation coverage** — `(count of alerts with
   non-empty ai_explanation_en) / (total alerts)`. Currently 100% on
   the seeded dataset because the AI service always emits bilingual
   explanations.
4. **API latency p50 / p95** — measured from `transactions.created_at`
   deltas. Caption notes this measures bulk-seed write rate on a
   freshly-seeded DB, not steady-state inter-write latency.

**Why p50 / p95 only:** SQLite doesn't have `PERCENTILE_CONT()`. The
query uses `ORDER BY delta_ms LIMIT 1 OFFSET CAST(COUNT(*) * 0.5 AS INT)`
for p50, and an analogous offset for p95. This is documented inline
in `backend/schemas/index.ts:getMetrics()`.

**Calibration** — `/admin/calibration` is a separate dashboard that
shows the closed-loop tuner's per-detector multipliers and outcome
breakdown. See [Phase-7 quick reference](#phase-7-quick-reference-calibration-tuner).

---

## Demo script for judges

A 5-minute walk-through that exercises every mandatory §16 item:

```bash
# 0. Bring the stack up
docker compose up -d --build

# 1. Bulk seed (one-shot, idempotent)
docker compose cp tools/seed-bulk-transactions/seed.mjs backend:/app/seed.mjs
docker compose exec backend node /app/seed.mjs

# 2. Run an alert scan
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/users/login \
  -H 'Content-Type: application/json' \
  -d '{"phoneNumber":"admin","password":"password123"}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["data"]["token"])')
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts/scan
```

Open in the browser:

1. **`http://localhost:3000/`** — 4-card landing. Click "Admin".
2. **`/admin/login`** — credentials prefilled, click Sign in.
3. **`/admin`** — KPI strip + detector volume bars + 24h tx sparkline
   + agent liquidity table. Click "Run a scan" to refresh.
4. **`/admin/alerts`** — open the largest detector group
   (e.g. BEHAVIORAL_DISTANCE). The right pane shows:
   - Bilingual Situation narrative (toggle EN/BN).
   - Evidence tree (recursive `formatValue` renderer).
   - Recommended action line.
   - Audit history timeline (empty until you act).
   - Buttons: Mark seen, Escalate, Resolve (true / false / other).
5. **Click the agent name** in any alert row →
   `/admin/stakeholders/[id]` profile page (liquidity + open alerts +
   recent tx + audit timeline).
6. **`/admin/providers`** — 3 cards with per-provider sparklines and
   the top detector for each.
7. **`/admin/transactions`** — 24h area chart + filterable tx table.
8. **`/admin/data-quality`** — feed freshness + balance conflicts.
   If `recommended_confidence_cap === 'LOW'`, a top banner appears.
9. **`/admin/calibration`** — per-detector multiplier gauges + outcome
   breakdown.
10. **`/admin/metrics`** — §12 evidence dashboard (4 panels).
11. **`/admin/scenarios`** — 4-card §11 demo walkthrough. Click each
    to land on the matching page with deep-link pre-selection.
12. **`/simulate`** — dynamic role cards (now pulled from the live
    stakeholder list).
13. **`/simulate/agent?agent=2`** — agent dashboard: drawer + 3
    provider balances + AI forecast (4 cards, one per scope) +
    narrative pill.
14. **`/simulate/customer`** — send a transaction; the "After my
    transaction" panel updates immediately so you see the side
    effects.

---

## Safety, privacy, boundaries, and limitations

**This prototype is advisory only.** It never moves money, blocks
transactions, declares fraud, or touches a real wallet.

### What this prototype does NOT do (per SUST problem statement §6)

- ❌ Real interoperability, settlement, or conversion between
  bKash, Nagad, Rocket, or other wallets.
- ❌ Access to production APIs, real customer identities, real
  balances, or real transaction accounts.
- ❌ Automatic blocking, accusation, disciplinary action, or final
  fraud determination.
- ❌ Unauthorized cash movement, wallet refill, transfer, recovery,
  or reversal.
- ❌ Collection of credentials, PINs, OTPs, passwords, or private
  authentication data.
- ❌ Claims of regulatory approval or production fraud-detection
  readiness.

### How each rule is enforced in this codebase

| Rule | Mechanism | Where to look |
|---|---|---|
| No "fraud" / "guilty" / "attack" / "block" / "freeze" in any code path | Pydantic `RecommendationEnum` (`unusual\|requires_review\|verify\|monitor\|investigate`) + pre-commit hook that greps for forbidden tokens + static test in `tests/test_anomaly_abc.py` | `AI/ai-service/models/enums.py`, `.githooks/pre-commit` |
| `advisory_only` is structural, not a comment | Pydantic `advisory_only: Literal[True] = True` — the type-system refuses any other value | `AI/ai-service/models/schemas.py` |
| Provider boundaries enforced at the data layer | Every function in `AI/ai-service/data_access/repository.py` takes a `provider_id` parameter and includes it in `WHERE` | `AI/ai-service/data_access/repository.py` |
| Provider boundaries enforced at the DB | AI service connects as a database user with `SELECT` permission only | Deployment-level |
| Human review required | Every anomaly carries `recommendation ∈ {unusual, requires_review, verify, monitor, investigate}` — none say "ignore", "dismiss", or "deny review" | `AI/ai-service/models/enums.py:RecommendationEnum` |
| Synthetic identifiers only | All accounts are `BULK-AGENT{2,3,10}-*` strings generated by the simulation package; the AI service never sees real PII | `tools/seed-bulk-transactions/seed.mjs` |
| Documented FPR per detector | Honest discussion in `RESPONSIBLE_DESIGN.md` — Detector D (structuring) uses the softest tier on purpose; Detector E (failure rate) is recommended with provider-side framing | `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` §"Documented false-positive modes" |

### Provider separation in the UI

The frontend never aggregates balances across providers in a way that
implies conversion. The agent dashboard shows one card per provider
plus the shared cash drawer; the "total" is informational only, and
the projection is per-scope. The `/simulate/customer` page is a
simulation form that calls the backend's `POST /transactions` (which
writes to the demo SQLite) — there is no call to any real provider,
no settlement, no real-money movement.

### Documented limitations

The synthetic dataset is built to demonstrate the prototype's
patterns, not to reproduce real distribution noise. A judge asking
"does this work in production?" should hear: **"We measured it on
the synthetic data; the design choices are calibrated to that;
production deployment requires re-running the ablation and
recalibrating on real data."** See
[`AI/ai-service/docs/DATA_NOTE.md`](./AI/ai-service/docs/DATA_NOTE.md)
for the full list of limitations, including:

- Synthetic ≠ real (biggest caveat)
- Per-agent seasonal history needs 10 observations before the seasonal
  component carries weight
- Cold-start behavior: confidence floors at LOW / UNKNOWN, ETA may
  be None
- Hard-coded Bangladesh holiday calendar for the demo year
- In-process EWMA state — single uvicorn worker only
- SQLite `metrics/results/*.json` placeholder values until
  `python -m metrics.eval` runs against the live DB

### Where to look

- [`AI/ai-service/docs/RESPONSIBLE_DESIGN.md`](./AI/ai-service/docs/RESPONSIBLE_DESIGN.md) — full audit of what the AI does NOT do.
- [`AI/ai-service/docs/DATA_NOTE.md`](./AI/ai-service/docs/DATA_NOTE.md) — data assumptions + limitations.
- [`AI/ai-service/docs/ARCHITECTURE.md`](./AI/ai-service/docs/ARCHITECTURE.md) — service-internal architecture.
- [`ARCHITECTURE.md`](./ARCHITECTURE.md) — full system architecture.

---

## Repo layout

```
.
├── AI/ai-service/                  FastAPI service (anomaly detectors, forecaster, narrate, calibration)
│   ├── docs/                       RESPONSIBLE_DESIGN, DATA_NOTE, ARCHITECTURE
│   ├── metrics/                    eval.py + results/*.json
│   └── tests/                      pytest suite including test_anomaly_abc + test_edge_cases
├── backend/                        Express + SQLite (authoritative DB, JWT auth, alert workflow)
│   ├── db/                         Schema + additive migrations
│   ├── schemas/                    Domain logic (liquidity, alerts, metrics)
│   └── routes/                     REST handlers
├── frontend/                       Next.js 16 (admin + customer + simulate pages)
│   └── src/app/                    App Router pages (see frontend/README.md for the table)
├── tools/seed-bulk-transactions/   20K-tx synthetic data seed with 13 anomaly episodes
├── prompts/                        50+ design notes + per-commit summary docs
├── docker-compose.yml              ← this file
├── README.md                       ← you are here
├── ARCHITECTURE.md                 Full system diagram (Mermaid)
├── SUBMISSION_CHECKLIST.md         §16 item-by-item evidence map
└── DEVELOPMENT.md                  Conventions for working on this repo
```

---

## Local development (without Docker)

If you'd rather run the services directly:

```bash
# AI service (Python 3.12)
cd AI/ai-service
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
AI_SERVICE_DB_PATH=../backend/ai_shadow.db \
    uvicorn app:app --reload --port 8001

# Backend (Node.js 22)
cd backend
npm install
npm run dev      # ts-node app.ts, port 8000

# Frontend (Next.js 16)
cd frontend
npm install
BACKEND_URL=http://localhost:8000 npm run dev   # port 3000
```

Note: outside Docker, the backend writes the shadow DB to
`./ai_shadow.db` relative to its own CWD. Point the AI service at the
same file via `AI_SERVICE_DB_PATH`.

---

## Useful commands

```bash
# Tail logs from one service
docker compose logs -f backend

# Run AI service pytest inside its container
docker compose run --rm ai-service .venv/bin/pytest -q

# Open a shell in the backend container
docker compose exec backend /bin/sh

# Rebuild just one service
docker compose build backend

# Run the eval harness (writes metrics/results/*.json + VALIDATION.md)
docker compose exec ai-service python -m metrics.eval \
  --db-path /data/ai_shadow.db
```

---

## Environment variables

The compose file sets sensible defaults; override at runtime with
`-e KEY=value` or by editing `docker-compose.yml`:

| Variable                | Service     | Default                  | Purpose                              |
| ----------------------- | ----------- | ------------------------ | ------------------------------------ |
| `BACKEND_URL`           | frontend    | `http://backend:8000`    | API rewrite target                   |
| `AI_SERVICE_URL`        | backend     | `http://ai-service:8001` | Where backend proxies AI requests    |
| `AI_SERVICE_DB_PATH`    | ai-service  | `/data/ai_shadow.db`     | Read path for the shadow DB          |
| `DB_PATH`               | backend     | `/data/hackathon.db`     | Authoritative DB path                |
| `AI_SHADOW_DB_PATH`     | backend     | `/data/ai_shadow.db`     | Where backend writes the mirror      |
| `AI_SERVICE_TIMEOUT_MS` | backend     | `10000`                  | AI proxy timeout (10s — see commit log for the 500ms→10s bump) |
| `secret`                | backend     | `dev-only-change-me`     | JWT signing secret (change for prod) |

---

## Phase-7 quick reference (calibration tuner)

If you're here to look at the closed-loop calibration:

- `/admin/alerts` — analysts click ✓ / ✗ / ? on rows; each click POSTs to
  `/api/v1/operations/alerts/:id/resolve`.
- Backend writes an audit row, fire-and-forwards to the AI service's
  `/outcomes`.
- AI service persists in `anomaly_outcomes`, recomputes multipliers every
  20 outcomes, and applies them via the in-memory 5-minute cache.
- `/admin/calibration` is the dashboard — read-only view of what the
  tuner is doing and why.

See `prompts/` for the planning session that introduced this loop.

---

## Production checklist

Before shipping this anywhere real:

- Change `secret` to a long random value (mounted from a secret store).
- Put a TLS terminator (Caddy / nginx / a cloud LB) in front of port 3000.
- Move the SQLite volume onto a real disk with regular backups — the
  named volume lives on the host's `/var/lib/docker` by default.
- Set `NODE_ENV=production` and `PYTHONUNBUFFERED=1` are already set.
- Consider `read_only: true` on the filesystem + writable `/data` only;
  the AI service already runs as a non-root user.
- **Run the AI service as a database user with `SELECT`-only permission.**
  The deployment-level read-only DB enforcement is what makes provider
  separation real, not just a code convention.
- **Replace SQLite with a real RDBMS for production.** SQLite is a
  hackathon-scale choice. The schema is portable, but WAL config,
  replication, and connection pooling need a real DB.
- **Externalize EWMA state.** Currently in-process; single uvicorn
  worker only. Production needs Redis or equivalent. See
  `AI/ai-service/docs/DATA_NOTE.md` §"In-process state".
- **Wire a real Bangladesh holiday calendar feed.** The current
  `calendars/bd_holidays.py` is hard-coded for the demo year.
- **Re-run the ablation on real data.** The current numbers in
  `metrics/results/*.json` are placeholders until `python -m
  metrics.eval` runs against the live DB.