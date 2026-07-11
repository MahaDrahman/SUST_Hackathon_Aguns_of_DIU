# Commit: Phase 5 — Device Fingerprint Propagation

**Date:** 2026-07-12
**What:** Add a stable `device_hash` column end-to-end (backend DB →
backend write-through → AI shadow schema) so the upcoming
`MULTI_ACCOUNT_LINKAGE` detector has a deterministic signal to link
multiple accounts sharing one device.

## Why

The production MFS mobile app will eventually send a real device
fingerprint, but until that ships we need *something* stable in the DB
so the detector isn't starved of input. The seed/sync/backfill paths
must all agree on the same hash for the same `(account_id, version)`
pair — otherwise the detector links the wrong accounts.

## What landed

- **`backend/db/index.ts`** — idempotent
  `ALTER TABLE transactions ADD COLUMN device_hash TEXT`.
- **`backend/db/seed.ts`** — `deriveDeviceHash(accountId)` helper;
  every seeded tx now carries one.
- **`backend/apis/ai-shadow.ts`** — schema mirror gets the column +
  `ix_tx_device_hash` partial index; the first-boot backfill
  SELECTs/INSERTs it; the per-tx sync includes it.
- **`backend/schemas/index.ts`** — `createTransaction()` accepts an
  optional `device_hash`. When the caller omits it, we derive
  `sha256(account_id + "|" + "device_v1")` so callers (legacy test
  paths, the demo seed) automatically get a stable signal without
  changing their call sites.
- **`AI/ai-service/data_access/connection.py`** — adds the
  `device_hash` column + `ix_tx_device_hash` index to the AI shadow
  schema so detector queries can use it.
- **`AI/ai-service/tests/conftest.py`** + **`tests/smoke/conftest.py`**
  — mirrors the column into the in-memory test DB so detector tests
  see the same shape as production.

## Forward-compat note

`sendTransaction` (in `backend/apis/operations.ts`) will start
passing `device_hash` through in the next commit alongside the
Phase-7 outcome endpoint — that file already imports the Phase-7
schema helpers, so this commit stops short of touching it to keep
the diff atomic and self-consistent.

The `device_v1` version string in `deriveDeviceHash` is **STABLE**.
Changing it invalidates hash matches across the demo seed,
first-boot backfill, and per-tx sync paths.