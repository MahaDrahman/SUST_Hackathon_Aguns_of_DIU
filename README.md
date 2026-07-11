# Multi-Provider MFS Agent

A multi-provider mobile financial services (MFS) decision-support prototype:
a Next.js admin/customer frontend, an Express backend with SQLite, and a
Python FastAPI AI service that runs 13+ unsupervised anomaly detectors and a
closed-loop calibration tuner driven by analyst outcomes.

## Quick start (Docker)

The whole stack — three services + a shared SQLite volume — comes up with
one command:

```bash
docker compose up --build
```

Then open:

| Service       | URL                      | Notes                                       |
| ------------- | ------------------------ | ------------------------------------------- |
| Frontend      | http://localhost:3000    | Admin/customer UI                           |
| Backend API   | http://localhost:8000    | Express, `/api/v1/*`                        |
| AI service    | http://localhost:8001    | FastAPI; also reachable via `/health`       |

`docker compose` brings the services up in dependency order
(`ai-service` → `backend` → `frontend`). The first boot takes a minute or
two for the npm/pip installs; subsequent boots are ~10 seconds.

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

* **`backend`** owns the source-of-truth DB (`hackathon.db`) and writes a
  translated mirror (`ai_shadow.db`) that matches the AI service's
  expected schema (TEXT provider_id enum, account_hash column, etc.).
* **`ai-service`** reads only the shadow DB and writes back the
  `anomaly_outcomes` / `active_thresholds` rows that drive the
  calibration tuner.
* **`frontend`** is the standalone Next.js bundle; the rewrite to
  `BACKEND_URL` is baked in at build time but can be overridden at
  runtime via the env var.

## Repo layout

```
.
├── AI/ai-service/         FastAPI service (anomaly detectors, forecaster)
├── backend/               Express + SQLite (authoritative DB, JWT auth)
├── frontend/              Next.js 16 (admin + customer pages)
├── docker-compose.yml     ← this file
├── .dockerignore
└── README.md              ← you are here
```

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
```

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
| `secret`                | backend     | `dev-only-change-me`     | JWT signing secret (change for prod) |

## Production checklist

Before shipping this anywhere real:

* Change `secret` to a long random value (mounted from a secret store).
* Put a TLS terminator (Caddy / nginx / a cloud LB) in front of port 3000.
* Move the SQLite volume onto a real disk with regular backups — the
  named volume lives on the host's `/var/lib/docker` by default.
* Set `NODE_ENV=production` and `PYTHONUNBUFFERED=1` are already set.
* Consider `read_only: true` on the filesystem + writable `/data` only;
  the AI service already runs as a non-root user.

## Phase-7 quick reference

If you're here to look at the closed-loop calibration:

* `/admin/alerts` — analysts click ✓ / ✗ / ? on rows; each click POSTs to
  `/api/v1/operations/alerts/:id/resolve`.
* Backend writes an audit row, fire-and-forwards to the AI service's
  `/outcomes`.
* AI service persists in `anomaly_outcomes`, recomputes multipliers every
  20 outcomes, and applies them via the in-memory 5-minute cache.
* `/admin/calibration` is the dashboard — read-only view of what the
  tuner is doing and why.

See `prompts/` for the planning session that introduced this loop.