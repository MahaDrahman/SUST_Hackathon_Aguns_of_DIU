# Commit: Submission checklist + README rewrite

**Date:** 2026-07-12
**What:** The user's request: *"based on this document, complete the
submission checklist; excluding the presentation slide; and update the
project's README.md file"*. Two new top-level docs + a comprehensive
README rewrite.

## Why

The SUST problem statement's §16 has 11 items, but the project
README had:

- **No §16 mapping** at all.
- **No content on safety / privacy / boundaries / limitations** —
  the single biggest gap, because §16.10 (and §6, §8, §14) all
  require explicit statements here.
- **No feature walk-through** linking pages to §7 / §11 / §12.
- **No demo script for judges** — judges had to reverse-engineer the
  page order from the sidebar.

The deeper docs (`AI/ai-service/docs/RESPONSIBLE_DESIGN.md`,
`AI/ai-service/docs/DATA_NOTE.md`, `AI/ai-service/docs/ARCHITECTURE.md`,
the 50+ entries in `prompts/`) had all the material; it just wasn't
reachable from the project root.

## What shipped

### New: `SUBMISSION_CHECKLIST.md`

Maps each §16 item (excluding presentation slide) to concrete
point-at-it evidence: file paths, endpoint URLs, page names, scenario
walkthroughs, and a live verification command for every item.

The doc has:

- A top summary table (all 10 covered items, status, evidence pointer).
- Item-by-item sections, each with a **"What we have"** + **"Where to
  look"** + **"Live evidence"** triple.
- A 5-minute demo script for judges.
- An "Out of scope" section naming what real production deployment
  would still need (real DB, real holiday calendar, externalized
  state, DB-user `SELECT`-only enforcement).

### Rewritten: `README.md`

The previous README was a tight 6.7KB focused on "bring the stack
up." The new one is a full submission-ready document with a table of
contents and 14 sections:

1. **What this prototype does** — 6 numbered bullets covering unified
   view, anomaly surfacing, evidence, routing, data quality, calibration.
2. **Quick start (Docker)** — same as before, plus a "Seed the demo
   database" subsection.
3. **Architecture** — same diagram, link to full `ARCHITECTURE.md`.
4. **Feature walk-through** — every page in the frontend mapped to a
   §7 / §11 / §16 row.
5. **Submission checklist (§16)** — the 10-item summary table pointing
   into `SUBMISSION_CHECKLIST.md`.
6. **§12 Metrics — what's measured** — the 4 metrics, why p50 / p95
   only (SQLite has no `PERCENTILE_CONT`).
7. **Demo script for judges** — copy-pasteable commands + 14-step
   browser walk-through.
8. **Safety, privacy, boundaries, and limitations** — the big new
   section. Includes the verbatim "what we do NOT do" list from §6,
   the enforcement-mechanism table mapping each rule to a file, the
   provider-separation in the UI section, and the limitations
   list.
9. **Repo layout** — directory tree.
10. **Local development (without Docker)** — same as before.
11. **Useful commands** — same as before, plus the
    `python -m metrics.eval` invocation.
12. **Environment variables** — same as before, plus
    `AI_SERVICE_TIMEOUT_MS` row.
13. **Phase-7 quick reference** — same as before.
14. **Production checklist** — same as before, plus 4 NEW items:
    "Run the AI service as a `SELECT`-only DB user", "Replace SQLite
    with a real RDBMS", "Externalize EWMA state", "Wire a real
    Bangladesh holiday calendar feed", "Re-run the ablation on real
    data".

### New: `prompts/2026-07-12-submission-checklist-and-readme.md` (this file)

The commit-doc.

## Mapping the §16 checklist to evidence

This is the same table from `SUBMISSION_CHECKLIST.md` (without the
file-path detail); the README and the checklist doc both reference
each other.

| §16 item | Status | One-line evidence |
|---|---|---|
| 1. ≥2 provider contexts | ✅ | `/admin/providers` — 3 cards (bKash, Nagad, Rocket) |
| 2. Shared cash + provider-specific balances | ✅ | `/simulate/agent` — drawer + 3 provider cards |
| 3. Forward-looking liquidity insight | ✅ | AI Forecast panel — 4-scope ETA bands (p10/p50/p90) |
| 4. Anomaly category with evidence | ✅ | 13 detectors; Evidence tree on `/admin/alerts` |
| 5. Human-review / careful risk language | ✅ | `RecommendationEnum` + pre-commit forbidden-language hook |
| 6. Alert routing / ownership / ack / escalation / resolution | ✅ | Owner column + audit timeline on `/admin/alerts` |
| 7. Repo + data + README + architecture | ✅ | This commit |
| 8. ≥3 measured metrics | ✅ | `/admin/metrics` (4 panels) |
| 9. Failure / uncertainty / FPR considerations | ✅ | `/admin/data-quality` + `/admin/calibration` |
| 10. Safety / privacy / boundaries / limitations | ✅ | New README section + `RESPONSIBLE_DESIGN.md` |
| 11. Presentation | ⊘ | Excluded per user instruction |

## What is intentionally out of scope

- **Item 11 (presentation slide)** — explicitly excluded by the user.
- **Running the eval harness** — `metrics/results/*.json` are
  placeholders. The README notes this in the §12 Metrics section
  and in the production checklist.
- **Replacing SQLite with a real RDBMS** — hackathon-scale choice;
  flagged in the production checklist.
- **Externalizing EWMA state** — known limitation documented in
  `DATA_NOTE.md`; flagged in the production checklist.
- **Real Bangladesh holiday calendar feed** — single swap-point
  (`AI/ai-service/calendars/bd_holidays.py`); flagged in the
  production checklist.
- **A live demo dataset beyond the bulk seed** — the seed embeds 13
  anomaly episodes (one per detector) for a complete walk-through;
  no further dataset is needed for the demo.

## Verification

The two deliverables are pure documentation; no code changes, so no
build / test verification is needed. To spot-check the doc accuracy:

```bash
# Doc renders correctly as markdown
cat README.md | head -50
cat SUBMISSION_CHECKLIST.md | head -50

# The "files referenced" in the doc actually exist
ls AI/ai-service/docs/RESPONSIBLE_DESIGN.md
ls AI/ai-service/docs/DATA_NOTE.md
ls AI/ai-service/docs/ARCHITECTURE.md
ls ARCHITECTURE.md
ls frontend/README.md
ls tools/seed-bulk-transactions/seed.mjs

# All 13 detector names appear in the anomaly service (cross-check §16.4)
grep -E "detect_(velocity|repeated_amounts|circular|balance_conflict|implausible_travel|failure_rate|fan_in|ratio_drift|counterparty_concentration|behavioral_distance|multi_account_linkage|graph_community|post_flag_churn)" \
  AI/ai-service/services/anomaly.py | head -20
```

## Files

### New
- `SUBMISSION_CHECKLIST.md` — §16 item-by-item evidence map
- `prompts/2026-07-12-submission-checklist-and-readme.md` (this file)

### Modified
- `README.md` — full rewrite (was 6.7KB quick-start, now 14 sections
  covering what / quick-start / architecture / features / §16 / §12
  / demo / safety+privacy+boundaries+limitations / repo / local dev
  / commands / env vars / phase-7 / production)

### Reused (not modified)
- `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` — the source of truth
  for the "what we don't do" claims. README's safety section links
  into this.
- `AI/ai-service/docs/DATA_NOTE.md` — the source of truth for
  limitations. README's safety section links into this.
- `AI/ai-service/docs/ARCHITECTURE.md` — service-internal architecture.
- `ARCHITECTURE.md` — full system architecture.
- `frontend/README.md` — page-by-page API dependency table.
- `tools/seed-bulk-transactions/seed.mjs` — the bulk data seeder
  referenced from the demo script.
- All `prompts/2026-07-12-*.md` and `prompts/{01..18}_*.md` — the
  engineering trail that establishes how every §16 capability was
  built.
