# Commit: Project reorganization — top-level prompts + briefs + dev tooling

**Date:** 2026-07-11
**What:** Move `AI/chunks/` and `AI/prompts/` content up one directory
level to a single `prompts/` tree at the repo root, plus surface the
two reference briefs and dev tooling.

## Why

The brief content (chunk specs, per-commit prompts, the actual problem
statement, the actual fraud-pattern brief) and the developer tooling
(`tools/setup-dev.sh`, `.githooks/pre-commit`) all belong at the repo
root, not nested under `AI/`. This matches the convention used by
similar hackathon projects and makes the brief findable when a judge
or contributor clones the repo.

## What changed

### Moved (renames)

`AI/chunks/02_pydantic_schemas_and_enums.md` → `prompts/02_pydantic_schemas_and_enums.md`
`AI/chunks/03_data_access_layer.md` → `prompts/03_data_access_layer.md`

`AI/prompts/2026-07-11-chunks-04-05-forecaster-router.md` → `prompts/2026-07-11-chunks-04-05-forecaster-router.md`
`AI/prompts/2026-07-11-fix-datetime-filter.md` → `prompts/2026-07-11-fix-datetime-filter.md`
`AI/prompts/2026-07-11-hybrid-prophet-forecast.md` → `prompts/2026-07-11-hybrid-prophet-forecast.md`
`AI/prompts/2026-07-11-training-progress.md` → `prompts/2026-07-11-training-progress.md`

All six moves are byte-for-byte identical (verified with `diff -q`).

### Newly tracked

`prompts/01_project_skeleton.md` — chunk 01 spec
`prompts/04_forecaster_service.md` — chunk 04 spec
`prompts/05_forecast_router.md` — chunk 05 spec
`prompts/06_anomaly_detectors_abce.md` — chunk 06 spec
`prompts/07_anomaly_detector_d_structuring.md` — chunk 07 spec
`prompts/08_anomaly_detector_e_failure_rate.md` — chunk 08 spec
`prompts/09_anomaly_ensemble_combiner.md` — chunk 09 spec
`prompts/10_anomaly_router.md` — chunk 10 spec
`prompts/11_data_quality_service.md` — chunk 11 spec
`prompts/12_narration_templates_and_router.md` — chunk 12 spec
`prompts/13_metrics_routes.md` — chunk 13 spec
`prompts/14_eval_script_and_validation.md` — chunk 14 spec
`prompts/15_observability_and_logging.md` — chunk 15 spec
`prompts/16_responsible_design_and_docs.md` — chunk 16 spec
`prompts/17_integration_smoke_tests.md` — chunk 17 spec
`prompts/18_final_polish_and_demo.md` — chunk 18 spec
`prompts/00_INDEX.md` — chunk index / reading order
`prompts/README.md` — per-commit-prompt convention
`prompts/2026-07-11-prompt-per-commit.md` — the per-commit prompt rule

`AI/frauds.md` — the 10-fraud-patterns brief
`AI/sust_hackathon_problem_statement.md` — the official problem statement
`DEVELOPMENT.md` — dev onboarding doc
`tools/setup-dev.sh` — dev env bootstrap script (executable)
`.githooks/pre-commit` — safety-net hook that enforces the
  per-commit prompt convention (rejects commits that don't stage a
  Markdown file under `prompts/`)

## Verification

- `git log --oneline --follow -1 prompts/02_*.md` shows the rename
  history is preserved
- `diff -q` between each moved file's pre-move HEAD content and the
  new top-level file confirmed byte-for-byte identity
- `.githooks/pre-commit` is executable (`chmod +x`) so the hook
  works once `git config core.hooksPath .githooks` is set

## Out of scope (intentionally NOT committed)

- `AI/data/fidfs_time_series_data-MFS Transactions.csv` — raw
  Bangladesh Bank input data; large, not project asset
- `AI/.cortexkit/` and `AI/.slim/` — tooling caches that already
  ignore themselves via their own `.gitignore` files
- The whitespace-only ruff format fixes in
  `AI/ai-service/services/`, `AI/ai-service/tests/` — separate commit
