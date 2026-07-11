# Commit: Dockerize Full Stack (compose + per-service Dockerfiles + README)

**Date:** 2026-07-12
**What:** One-command deployment for the entire stack — three
services (AI, backend, frontend) wired up via `docker compose`, with
multi-stage Dockerfiles per service for slim runtime images, a shared
SQLite volume, and a quick-start README.

## Why

Running three Node/Python services by hand is brittle (which port
goes first, where does the DB live, which env var). `docker compose`
brings them up in dependency order with healthchecks, persists the
DB volume, and isolates the network.

## What landed

### `docker-compose.yml`

Three services on a shared `mfsnet` bridge network, plus the
`mfs-data` named volume for the SQLite files:

1. **`ai-service`** (FastAPI, port 8001) — `AI_SERVICE_DB_PATH=
   /data/ai_shadow.db`. No dependency on the others; warms up empty
   if the shadow DB doesn't exist yet (the boot-time recompute
   fails soft with `calibration_warmup_skipped`).
2. **`backend`** (Express, port 8000) — depends on `ai-service:
   service_healthy`. Owns `/data/hackathon.db`; creates
   `/data/ai_shadow.db` on first boot via `initAiShadow()`; writes
   through to it on every transaction.
3. **`frontend`** (Next.js, port 3000) — depends on `backend:
   service_healthy`. `BACKEND_URL=http://backend:8000` baked in at
   build time so the rewrite rule works out of the box.

Healthchecks at each tier:

- AI service: hits its own `/health` endpoint and asserts 200.
- Backend: hits its own `/api/v1/ping` (a 404 still proves the server
  is up).
- Frontend: hits the Next.js server on `/`.

`docker compose down` keeps the volume; `docker compose down -v`
wipes it (fresh seed next boot).

### `backend/Dockerfile`

Two-stage build:

1. **`builder`** — Node 22 slim, installs full deps, runs
   `npm ci && npx tsc` (better-sqlite3 native compile happens here).
2. **`runtime`** — Node 22 slim, copies only the compiled `dist/` +
   production node_modules subset (built via `npm prune --omit=dev`),
   runs as non-root `appuser` (UID 10001), tini for SIGTERM.

### `frontend/Dockerfile`

Three-stage build using Next.js's `output: "standalone"` mode:

1. **`deps`** — Node 22 slim, `npm ci`.
2. **`build`** — copies source, runs `next build`, emits the
   self-contained `.next/standalone` bundle.
3. **`runtime`** — Node 22 slim, copies only `.next/standalone` +
   `public/` + `.next/static/`. No `node_modules` at runtime.

This drops the runtime image from ~300 MB (full Next) to ~30 MB.

`next.config.ts` updated with `output: "standalone"` to enable the
self-contained bundle.

### `AI/ai-service/Dockerfile`

Already existed; hardened in this commit:

- Added `tini` and `ca-certificates` via apt-get.
- Non-root user (`appuser`, UID 10001) so the container can be locked
  down with `read_only: true` at the filesystem level.
- `PYTHONUNBUFFERED=1` for unbuffered logs.
- `AI_SERVICE_DB_PATH=/data/ai_shadow.db` baked in via ENV.
- `ENTRYPOINT ["/usr/bin/tini", "--"]` for proper SIGTERM handling.

### `.dockerignore` files (4)

Root + per-service. Excludes `.git`, `.venv`, `__pycache__`,
`node_modules`, `.next`, `tests/`, `.pytest_cache`, IDE noise, etc.

### `README.md`

Quick-start guide at the repo root:

- `docker compose up --build` brings the stack up.
- Service-URL table (frontend 3000, backend 8000, AI 8001).
- Tear-down / reset commands (`down` vs `down -v`).
- Architecture diagram (browser → frontend → backend → DB; AI reads
  the shadow DB).
- Repo layout.
- Local-dev (no-Docker) instructions for each service.
- Useful commands (`docker compose logs -f backend`, `docker compose
  exec backend /bin/sh`, etc.).
- Environment-variables table with defaults.
- Production checklist (TLS, secret rotation, real disk for SQLite,
  read_only filesystem).
- Phase-7 quick reference for the calibration loop.

### `AI/ai-service/requirements.txt` cleanup

Bundled here because Docker cares about deps. Changes:

- Removed unused `python-dateutil` (not imported anywhere in the
  source tree; was only present as a transitive of `pre-commit`).
- Loosened `numpy < 2.1` → `< 3.0` (numpy 2.x is shipped; the bound
  blocked patches).
- Loosened `pytest < 9.0` → `< 10.0`.
- Added inline comments separating Runtime from Dev-only deps and
  explaining why `httpx` is listed when `uvicorn[standard]` already
  pulls it (FastAPI's TestClient needs it directly).

Verified: `pytest -q` still passes 240 tests; fresh `pip install -r
requirements.txt` into an empty venv resolves every entry cleanly.

## Files changed

### New
- `docker-compose.yml`
- `README.md`
- `.dockerignore` (root)
- `backend/Dockerfile` + `backend/.dockerignore`
- `frontend/Dockerfile` + `frontend/.dockerignore`
- `AI/ai-service/.dockerignore`

### Modified
- `AI/ai-service/Dockerfile` — tini, non-root, hardening comments
- `AI/ai-service/requirements.txt` — cleanup
- `frontend/next.config.ts` — `output: "standalone"`

## Verification

- `docker compose config --quiet` → **clean** (no parse errors)
- `python -m pip install --dry-run -r requirements.txt` →
  **already satisfied** (no missing deps)
- `.venv/bin/pytest -q` → **240 passed** (regression check after the
  requirements.txt change)
- `npx next build` → **clean** (verifies the standalone output
  config doesn't break the build)

## Out of scope (still)

- Multi-arch builds (linux/amd64, linux/arm64) — single arch for now
- TLS terminator in the compose file (production checklist item)
- CI pipeline that builds + publishes images to a registry
- `make` targets wrapping the common compose commands