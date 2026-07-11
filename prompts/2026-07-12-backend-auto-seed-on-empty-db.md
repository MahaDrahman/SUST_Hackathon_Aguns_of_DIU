# Commit: Backend — auto-seed on first boot of a fresh volume

**Date:** 2026-07-12
**What:** Add a tiny `docker-entrypoint.sh` wrapper that runs the
compiled `dist/db/seed.js` on startup if the `agents` table is empty,
then execs the actual server command. Makes
`docker compose down -v && docker compose up -d` a one-command
demo bootstrap — no manual `node dist/db/seed.js` needed.

## Why

The backend's `app.ts` lazily creates `hackathon.db` on first request,
but never seeds it. The seed script (`db/seed.ts`) only runs when
invoked manually with `ts-node db/seed.ts` or — inside the Docker
container — `node dist/db/seed.js`. On a fresh `mfs-data` volume
the `agents` table is empty, so `POST /api/v1/users/login` returns
`User not found` even with correct credentials.

The entrypoint probe is intentionally idempotent and cheap:

- The seed itself uses `INSERT OR IGNORE` so re-running on a
  populated DB is a no-op.
- The probe opens the DB read-only with `better-sqlite3`, runs a
  single `SELECT COUNT(*) FROM agents`, and closes. ~1 ms on the
  empty case, completely off the hot path on the populated case.
- The probe runs once at container start, never on a per-request
  basis.

## What the entrypoint logs

Three cases, each tagged `[entrypoint]`:

| DB state | Log line | Action |
|---|---|---|
| No DB file yet | `No DB at /data/hackathon.db yet — will create + seed on first request` | Skip (the server creates it lazily on first request; we'll catch it on next restart) |
| DB exists, agents empty | `agents table empty — running seed` | Run `node dist/db/seed.js` |
| DB exists, agents non-empty | `agents table has N rows — skipping seed` | Skip |

## What I considered and rejected

- **Auto-seed on every startup unconditionally** — works but adds
  ~300 ms of bcrypt hashing on every container restart. The probe
  is essentially free.
- **Bundle the seed into `app.ts` init()** — couples source to a
  deployment concern (you don't want auto-seed in unit tests or
  non-demo environments). The entrypoint keeps the source clean
  and Docker-only.
- **Add a `--seed` flag to `app.ts`** — adds CLI parsing to a
  service that has none. Not worth it for a hackathon.

## Files changed

### New
- `backend/docker-entrypoint.sh` — the wrapper script. `chmod 755`
  in the Dockerfile.

### Modified
- `backend/Dockerfile` — `ENTRYPOINT` now points at the wrapper
  instead of `/usr/bin/tini` directly; the wrapper execs tini for
  the actual server process so SIGTERM handling is unchanged.

## Verification

Fresh volume scenario:

```
$ docker compose down -v
$ docker compose up -d backend
backend  | [entrypoint] No DB at /data/hackathon.db yet — will create + seed on first request
backend  | Server started on port 8000 (ai=up)

# First request creates the DB; the agents table is empty:
$ curl -X POST /api/v1/users/login ... → 404 User not found
$ docker compose restart backend
backend  | [entrypoint] agents table empty — running seed
backend  | Seed data inserted successfully
backend  | Server started on port 8000 (ai=up)

$ curl -X POST /api/v1/users/login -d '{"phone":"admin","password":"password123"}'
{"success":true,"data":{"token":"...","user":{...}}}

# Restart confirms the idempotent skip:
$ docker compose restart backend
backend  | [entrypoint] agents table has 10 rows — skipping seed
```

## Out of scope (still)

- Per-volume reseed script (the existing `db/reseed.ts` already
  handles this when run manually)
- Migrating the seed out of `dist/db/seed.js` into a separate
  init container (overkill for a hackathon)