# Commit: Ruff-format polish across phase-3 source

**Date:** 2026-07-11
**What:** Apply `ruff format` to the dozen files that ruff's
lint+format hooks wanted to reformat but hadn't been touched since
the phase-3 chunks landed.

## Why

When phase 3 was originally committed, ruff-format hadn't been
re-run on the full repo, so a handful of files (logging config,
middleware, several test files) were slightly out of repo style —
collections one-element-per-line vs single-line, blank lines
missing around imports, docstring quoting style, etc. Running
`pre-commit run --all-files` exposes them. Cleaning them up keeps CI
green and keeps the next contributor from seeing format-noise in the
diff.

## What changed

All changes are pure formatting (line breaks, quote style, blank
lines around imports). No semantic change. Verified:

- `pytest -q` → 198 passed (same as before)
- `git diff -w` (ignore all inline whitespace) shows that the
  remaining differences are blank-line additions and line-wrap
  groupings — no logic edits

### Files touched (12)

`AI/ai-service/services/logging_config.py`
`AI/ai-service/services/middleware.py`
`AI/ai-service/tests/smoke/test_scenario_a_shortage.py`
`AI/ai-service/tests/smoke/test_scenario_b_composite_anomaly.py`
`AI/ai-service/tests/smoke/test_scenario_c_stale_feed.py`
`AI/ai-service/tests/smoke/test_scenario_d_coordination.py`
`AI/ai-service/tests/test_anomaly_abc.py`
`AI/ai-service/tests/test_anomaly_d_structuring.py`
`AI/ai-service/tests/test_anomaly_router.py`
`AI/ai-service/tests/test_edge_cases.py`
`AI/ai-service/tests/test_metrics_routes.py`
`AI/ai-service/tests/test_observability.py`

## Verification

- `pytest -q` → **198 passed in 3.86 s**
- `pre-commit run ruff --all-files` → Passed (no remaining lint or
  format noise)

## Out of scope

- Source reformatting that would change imports / function
  signatures — out of scope; only style/format.
- Any phase-4 detector / response-map changes — already committed
  separately as `feat: phase 4 — all 10 fraud patterns + bilingual
  response map` (commit `2f739c8`).
