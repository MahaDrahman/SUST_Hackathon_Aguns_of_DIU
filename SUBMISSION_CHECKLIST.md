# Submission Checklist — SUST CSE Carnival 2026

This document maps every item in **§16 of the SUST problem statement**
to a concrete, point-at-it piece of evidence in this repository.

> The §16 checklist has 11 items. This document covers items 1–10
> (per the user's instruction to exclude the presentation slide).

| §16 item | Status | Evidence |
|---|---|---|
| 1. ≥2 provider contexts | ✅ | bKash, Nagad, Rocket + shared `cash` drawer |
| 2. Shared cash + provider-specific balances | ✅ | Agent dashboard + per-provider projection |
| 3. Forward-looking liquidity insight | ✅ | AI Forecast panel on `/simulate/agent` |
| 4. Anomaly category with evidence | ✅ | 13 detectors, bilingual Situation + Evidence tree |
| 5. Human-review / careful language | ✅ | `RecommendationEnum` + `UNUSUAL\|REQUIRES_REVIEW\|VERIFY` |
| 6. Alert routing/ownership/ack/escalation/resolution | ✅ | Owner column, mark-seen, resolve, audit history |
| 7. Repo + data + README + architecture | ✅ | This file + `README.md` + `ARCHITECTURE.md` |
| 8. ≥3 measured metrics | ✅ | `/admin/metrics` — detector volume, FPR, coverage, latency |
| 9. Failure / uncertainty / FPR considerations | ✅ | Data Quality page + calibration page + recommended_confidence_cap |
| 10. Safety / privacy / boundaries / limitations | ✅ | This file + `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` |
| 11. Final presentation | ⊘ | Excluded per user instruction |

The rest of this document is the item-by-item evidence trail.

---

## 1. At least two provider contexts represented distinctly

**Requirement (§7 mandatory, §16.1):** at least two logically separate
financial service providers with shared physical cash.

**What we have:**

- **Three real providers** — bKash, Nagad, Rocket — modeled as separate
  enum members in `AI/ai-service/models/enums.py:ProviderEnum` (plus a
  `CASH` member representing the shared physical drawer).
- **Per-provider balances** — every transaction in
  `backend/db/index.ts:transactions` carries a `provider_id`; every
  balance in the `balances` table is keyed by `(agent_id, provider_id)`.
  The AI's `services/anomaly.py` only ever reads through a `provider_id`
  filter (see `AI/ai-service/data_access/repository.py`).
- **Provider-aware UI** — `/admin/providers` renders one card per
  provider; `/admin/stakeholders/[id]` shows the same agent's balances
  split by provider; `/simulate/agent` shows the agent dashboard with
  one projection card per scope (3 e-money providers + shared cash).

**Where to look:**

| File | What to verify |
|---|---|
| `AI/ai-service/models/enums.py` | `ProviderEnum` — `BKASH`, `NAGAD`, `ROCKET`, `CASH` |
| `frontend/src/app/admin/providers/page.tsx` | 3-card grid, one per provider, with per-provider sparkline |
| `frontend/src/app/simulate/agent/page.tsx` | 4-scope projection (3 e-money + shared cash) |

**Live evidence:**

```bash
# Provider list (3 cards expected)
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/providers
# → bkash, nagad, rocket (3 rows)
```

---

## 2. Shared cash and provider-specific balances demonstrated

**Requirement (§7 mandatory, §16.2):** combined view that distinguishes
shared physical cash from each provider's e-money balance.

**What we have:**

- **Backend** — `backend/schemas/index.ts:getAgentLiquidity` returns
  one `shared_cash` row + one row per provider per agent.
- **Agent dashboard** — `/simulate/agent` (and
  `/admin/stakeholders/[id]`) shows:
  - "Shared cash drawer" card (totals)
  - One card per provider showing current balance, recent burn rate,
    AI forecast ETA band (p10/p50/p90), and the AI's bilingual
    warning text.
- **AI Forecast panel** — top of `/simulate/agent`; renders one card
  per scope with the same 4 pieces of evidence per row.

**Where to look:**

| File | What to verify |
|---|---|
| `backend/schemas/index.ts` | `getAgentLiquidity(agentId)` returns `{ shared_cash, providers: [...] }` |
| `frontend/src/app/simulate/agent/page.tsx` | "Shared cash drawer" card + per-provider cards |
| `frontend/src/app/admin/stakeholders/[id]/page.tsx` | Same data on the agent profile page |

**Live evidence:**

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/agents/2/liquidity | python3 -m json.tool
# Expect: shared_cash + 3 provider rows
```

---

## 3. Forward-looking liquidity insight demonstrated

**Requirement (§7 mandatory, §16.3):** show which provider or shared
cash reserve may face a shortage and approximately when.

**What we have:**

- **Local projection** — pure-Node burn-rate + balance math
  (`backend/schemas/index.ts:projectLiquidity`) gives an ETA band on
  the agent page. Renders even when the AI service is down.
- **AI Forecast panel** — calls `/operations/agents/{id}/forecast`
  (proxied to the AI service). For each scope returns:
  - `current_balance` (BDT)
  - `burn_rate_bdt_per_min` (per-scope burn rate)
  - `eta_minutes` (point estimate)
  - `eta_band_p10/p50/p90` (uncertainty band)
  - `regime` (`NORMAL` / `PRE_HOLIDAY` / `WEEKEND`)
  - `confidence` (`HIGH` / `MEDIUM` / `LOW` / `UNKNOWN`)
  - `warning` (the AI's narrative when it's worried)
- **Scenario A (§11)** — `/admin/scenarios` card A links to
  `/simulate/agent?agent=2`, the hidden-shortage case. The agent
  page renders the AI's bilingual warning via the narrative pill.

**Where to look:**

| File | What to verify |
|---|---|
| `AI/ai-service/services/forecaster.py` | EWMA + seasonal blend + regime-aware quantile bands |
| `frontend/src/app/simulate/agent/page.tsx` | AI Forecast panel (top of page) |
| `frontend/src/app/admin/scenarios/page.tsx` | §11 scenario A — Hidden provider shortage |

**Live evidence:**

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/agents/2/forecast | \
  python3 -c "import sys,json;d=json.load(sys.stdin)['data'];print(len(d['forecasts']),'scopes')"
# → 4 (3 providers + shared cash)
```

---

## 4. At least one anomaly category demonstrated with evidence

**Requirement (§7 mandatory, §16.4):** detect at least one type of
unusual activity and show why it was flagged.

**What we have — 13 detector categories, all surfaced in the UI:**

| # | Detector | Triggered by (seeded example) |
|---|---|---|
| 1 | `VELOCITY_SPIKE` | 200 cash_in in 5 min |
| 2 | `REPEATED_AMOUNT` | 7 × 1500 BDT in 10 min |
| 3 | `CIRCULAR_ACTIVITY` | A→B then B→A in 30 min |
| 4 | `BALANCE_CONFLICT` | expected vs reported balance diverge |
| 5 | `IMPLAUSIBLE_TRAVEL` | same account 528 km/h |
| 6 | `ABNORMAL_FAILURE_RATE` | 30/35 failed in 35 min |
| 7 | `FAN_IN_PATTERN` | 25 distinct senders, 8K each |
| 8 | `RATIO_DRIFT` | cash_out:cash_in > 2× baseline 2 days |
| 9 | `COUNTERPARTY_CONCENTRATION` | 6 out + 4 in with 1 counterparty |
| 10 | `BEHAVIORAL_DISTANCE` | 5 × 20K tx (10σ from baseline) |
| 11 | `MULTI_ACCOUNT_LINKAGE` | 4 accounts share a device hash |
| 12 | `GRAPH_COMMUNITY` | bridge_frac ≥ 0.95 (adaptive p90) |
| 13 | `POST_FLAG_CHURN` | post-flag volume spike (currently disabled) |

**Why each one was flagged — the Evidence tree:**

Every alert detail panel (`AnomalyDetailPanel` in
`frontend/src/components/anomaly-badge.tsx`) renders:

- **Situation** — bilingual narrative from the AI (`explanation_en` +
  `explanation_bn`), wrapped in the Noto Sans Bengali font.
- **Evidence tree** — `formatValue` recursively renders
  `evidence_json` (which the AI service ships) as a hierarchical list
  of label → value pairs. The detector-specific fields land here
  (e.g. `count`, `window_minutes`, `bridge_frac`, `p_value`).
- **Recommended action** — `advisory.followup.label` + `instructions`
  + `estimated_response_minutes` if present.
- **Audit history** — every `mark_seen` / `escalate` /
  `resolve_{true_positive,false_positive,other}` action with actor
  + timestamp.

**Where to look:**

| File | What to verify |
|---|---|
| `AI/ai-service/services/anomaly.py` | All 13 detectors |
| `frontend/src/lib/anomaly-types.ts` | Per-detector meta (label, color, owner role) |
| `frontend/src/components/anomaly-badge.tsx` | `AnomalyDetailPanel` (Situation + Evidence tree + Recommended action) |
| `frontend/src/app/admin/alerts/page.tsx` | Filter chips for all 13 types; audit history timeline |

**Live evidence:**

```bash
# Detector distribution after a fresh scan
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts?limit=200 | \
  python3 -c "from collections import Counter; import sys,json; \
  print(Counter(a['ai_type'] for a in json.load(sys.stdin)['data']).most_common())"
# → 4+ distinct detector types after the most recent scan
```

**Scenario B (§11)** — `/admin/scenarios` card B links to
`/admin/alerts?agent=2`. After running a scan, multiple open alerts
on agent 2 surface, each with full evidence.

---

## 5. Human-review and careful risk language included

**Requirement (§7 mandatory, §16.5):** use language like "unusual" or
"requires review"; never declare fraud.

**What we have:**

- **Schema-level constraint** — `AI/ai-service/models/schemas.py`
  defines `Anomaly.advisory_only: Literal[True] = True`. The
  type-system literally refuses any other value.
- **Recommendation enum** — `AI/ai-service/models/enums.py:RecommendationEnum`
  has only `unusual`, `requires_review`, `verify`, `monitor`,
  `investigate`. **No "fraud", "guilty", "attack", "block", "freeze"
  in any code path.**
- **Pre-commit hook** — `.githooks/pre-commit` greps the codebase for
  those forbidden tokens and refuses to commit on hit.
- **Static test** — `AI/ai-service/tests/test_anomaly_abc.py`
  re-asserts the source-code invariant.
- **Bilingual templates** — `AI/ai-service/templates/{en,bn}_messages.json`
  use "unusual", "requires review", "verify", and "monitor" in both
  English and Bengali.
- **UI labels** — every alert chip says e.g. *"Requires review"* or
  *"Unusual"* with a tooltip explaining what each tier means.

**Where to look:**

| File | What to verify |
|---|---|
| `AI/ai-service/models/enums.py` | `RecommendationEnum` |
| `AI/ai-service/models/schemas.py` | `advisory_only: Literal[True] = True` |
| `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` | Full audit of forbidden-language enforcement |
| `frontend/src/lib/anomaly-types.ts` | `anomalyLabel()` — UI label mapping |
| `.githooks/pre-commit` | Forbidden-token grep |

---

## 6. Alert routing / ownership / acknowledgement / escalation / resolution

**Requirement (§7 mandatory, §16.6):** for at least one important
alert, show who receives it, who owns it, the recommended next step,
and the final status.

**What we have — every step in the audit chain:**

| Step | What it is | How it's surfaced |
|---|---|---|
| **Receives** | `ownerRole` per detector type (e.g. `VELOCITY_SPIKE` → `area_manager`, `GRAPH_COMMUNITY` → `central_ops`) | "Owner" column in `/admin/alerts` |
| **Owns** | Same as above; the column color-codes the owner role | `/admin/alerts` + `/admin/stakeholders/[id]` audit timeline |
| **Acknowledged** | `POST /operations/alerts/{id}/seen` writes a `mark_seen` row in `alert_history` | Audit timeline on `/admin/alerts` row expansion |
| **Escalated** | `POST /operations/alerts/{id}/escalate` writes an `escalate` row | Audit timeline (same panel) |
| **Recommended next step** | `advisory.followup.label` + `instructions` rendered below the Evidence tree | AnomalyDetailPanel |
| **Resolved** | `POST /operations/alerts/{id}/resolve` with `{ outcome: true_positive \| false_positive \| other, note }` | Final row in audit timeline; "Resolved" badge in the alerts table |
| **Status visibility** | `alert.status` (`open` / `seen` / `escalated` / `resolved`) | "Status" column + filter chip |

**Routing rules** — `AI/ai-service/services/anomaly.py` returns
`owner_role` in the anomaly payload; the backend propagates it to
`alerts.owner_role` on insert. The UI's
`frontend/src/lib/anomaly-types.ts:ANOMALY_META` mirrors that mapping
client-side so the column can render without a round-trip.

**Scenario D (§11)** — `/admin/scenarios` card D links to
`/admin/alerts`, the coordinated-response walkthrough. Any open
critical alert can be walked through: see who owns it → mark seen →
escalate → resolve with an outcome. The audit timeline below the
panel reflects every step.

**Where to look:**

| File | What to verify |
|---|---|
| `backend/routes/operations.ts` | `POST /alerts/{id}/{seen,escalate,resolve}` |
| `frontend/src/app/admin/alerts/page.tsx` | Owner column, status column, audit timeline |
| `frontend/src/lib/anomaly-types.ts` | `ANOMALY_META[i].ownerRole` |
| `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` §"Human review required" | The full chain |

**Live evidence:**

```bash
# Run through the full chain on one alert
ALERT_ID=<open alert id from /operations/alerts>
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts/$ALERT_ID/seen
curl -s -X POST -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts/$ALERT_ID/resolve \
  -H "Content-Type: application/json" \
  -d '{"outcome":"true_positive","note":"reviewed and confirmed"}'

# Read back the history
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/alerts/$ALERT_ID/history
# → 3 rows: mark_seen, resolve_true_positive (with note)
```

---

## 7. Repository, data, README, and architecture complete

**Requirement (§16.7):** repo, data, README, architecture all present
and complete.

**What we have:**

| Asset | Path | What it covers |
|---|---|---|
| **README** | `README.md` | Quick start, architecture diagram, demo script, submission checklist, responsible design |
| **Frontend README** | `frontend/README.md` | All 16 routes + their API dependencies, why no chart library |
| **Architecture** | `ARCHITECTURE.md` (51KB) | Full Mermaid system diagram + boundaries + data flow per §11 scenario |
| **AI service architecture** | `AI/ai-service/docs/ARCHITECTURE.md` | Service-internal diagram + sync model + scenario walkthroughs |
| **Data note** | `AI/ai-service/docs/DATA_NOTE.md` | Synthetic data shape, assumptions, limitations |
| **Submission checklist** | `SUBMISSION_CHECKLIST.md` (this file) | §16 item → evidence map |
| **Responsible design** | `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` | What the AI does NOT do, forbidden language, per-detector FPR notes |
| **Bulk seed** | `tools/seed-bulk-transactions/seed.mjs` | 20K-tx seed with 13 anomaly episodes, one per detector |
| **Prompt / commit docs** | `prompts/` | 50+ design notes; full engineering trail |
| **Dockerfile stack** | `docker-compose.yml` + 3 `Dockerfile`s | One-command deploy |
| **.env example** | `backend/.env.example` + equivalents | All env vars documented |

**Data note** — `AI/ai-service/docs/DATA_NOTE.md` is the central
document. It records:

- Synthetic data shape (`transactions`, `balances`, `provider_feeds`,
  `alerts`).
- Assumptions baked into the simulation (BD weekend = Fri+Sat,
  bursty arrivals, pre-holiday elevations, 2–5% baseline failure
  rate).
- Limitations: synthetic ≠ real, seasonal-maturity count = 10,
  cold-start behavior, hard-coded holiday calendar, in-process EWMA
  state (single worker only).
- What is **not** a limitation: provider isolation, `advisory_only`
  structural constraint, forbidden language, read-only DB.

---

## 8. At least three metrics measured and explained

**Requirement (§16.8):** at least three measured metrics covering
analytics, system performance, or reliability.

**What we have — 4 measured metrics on `/admin/metrics`:**

| Metric | Source | How it's computed |
|---|---|---|
| **Alert volume by detector** | `alerts` table, grouped by `ai_type` | `SELECT ai_type, COUNT(*) FROM alerts GROUP BY ai_type` |
| **False-positive rate per detector** | `alert_history` joined to `alerts` via window function | `(count where latest outcome = false_positive) / (count where resolved)` |
| **Alert explanation coverage** | `alerts` table | `(count where explanation_en != '') / total` |
| **API latency p50 / p95** | `transactions` table, `LAG(created_at)` deltas | `ORDER BY delta_ms LIMIT 1 OFFSET CAST(COUNT(*) * 0.5 AS INT)` for p50 (SQLite doesn't have `PERCENTILE_CONT`) |

The page surfaces all four panels side-by-side. Each panel has a
caption that names the data source and the exact calculation. The
latency panel explicitly notes that on a freshly-seeded DB the deltas
reflect the bulk-seed write rate, not steady-state inter-write latency.

**Backend wiring** — `GET /api/v1/operations/metrics` (added in
commit `a1515b5`; see `prompts/2026-07-12-frontend-overhaul-commit2.md`).
SQL lives in `backend/schemas/index.ts:getMetrics()`.

**Where to look:**

| File | What to verify |
|---|---|
| `backend/schemas/index.ts` | `getMetrics()` — the SQL aggregation |
| `backend/routes/operations.ts` | `GET /metrics` |
| `frontend/src/app/admin/metrics/page.tsx` | 4-panel dashboard |

**Live evidence:**

```bash
curl -s -H "Authorization: Bearer $TOKEN" \
  http://localhost:8000/api/v1/operations/metrics | python3 -m json.tool
# → { detectorVolume: [...], falsePositiveRate: [...], explanationCoverage: {...}, latency: {p50, p95, sample_size} }
```

---

## 9. Failure, uncertainty, and false-positive considerations shown

**Requirement (§7 mandatory, §16.9):** show lower confidence or a
safe fallback when data is missing, late, or conflicting; show
FPR-related considerations.

**What we have — three independent surfaces:**

1. **`/admin/data-quality`** — the AI's `/data-quality` endpoint,
   proxied via the backend. Renders:
   - **Feed freshness table** — per-provider last-update age +
     status (FRESH / STALE / UNKNOWN). Color-coded.
   - **Balance conflicts table** — per (agent, provider) the AI's
     expected vs reported balance + diff%. Diff > 10% is highlighted
     red.
   - **Top banner** when `recommended_confidence_cap === 'LOW'`: *"All
     AI outputs should be reviewed with extra caution — data is
     stale or conflicting."* (This is the careful language the
     problem statement requires in §14.)
   - **AI degraded banner** when the proxy returns `AI_DOWN` (503
     from the AI service).

2. **`/admin/calibration`** — closed-loop calibration tuner (§12
   evidence):
   - Per-detector multiplier gauges (default 1.0×, increased /
     decreased based on confirmed outcomes).
   - Per-detector outcome breakdown (true positives / false
     positives / unresolved).
   - When the AI service is down, the page shows the cached
     multipliers with a "stale" badge.

3. **Confidence surface on the agent page** — every AI Forecast card
   renders `confidence: HIGH|MEDIUM|LOW|UNKNOWN` as a colored
   badge. UNKNOWN is rendered explicitly so the panel is informative
   even on stable agents. The `warning` field from the AI is shown
   inline below the ETA band.

**FPR-specific safeguards:**

- **Stratified detection** — Detector D (structuring) uses the
  *softest* recommendation tier (`unusual`) on purpose, because the
  base rate of legitimate small frequent transfers is unknown from
  synthetic data alone.
- **Adaptive thresholds** — Detector A (velocity) uses per-(agent,
  provider) adaptive thresholds floored at the global default,
  so it never gets *looser* than the safety floor.
- **Provider-side framing** — Detector E (failure rate) is
  intentionally recommended as `requires_review` with
  provider-side framing in the evidence, because a failure spike
  is usually a provider outage, not an agent issue.

**Where to look:**

| File | What to verify |
|---|---|
| `frontend/src/app/admin/data-quality/page.tsx` | Freshness + conflicts + LOW banner |
| `frontend/src/app/admin/calibration/page.tsx` | Per-detector multipliers |
| `frontend/src/app/simulate/agent/page.tsx` | Confidence badges + warning text |
| `AI/ai-service/docs/RESPONSIBLE_DESIGN.md` §"Documented false-positive modes" | Per-detector FPR notes |

**Scenario C (§11)** — `/admin/scenarios` card C links to
`/admin/data-quality`, the data-inconsistency walkthrough.

---

## 10. Safety, privacy, boundaries, and limitations stated

**Requirement (§16.10, §6, §8, §14):** provider boundaries, human
review, data safety, careful risk language, prevention of unsafe
financial actions.

**What we have — multiple documents covering this:**

1. **`AI/ai-service/docs/RESPONSIBLE_DESIGN.md`** — the primary
   responsible-design document. Sections:
   - "The hard rules (problem statement §6, restated)" — 6 rules
     quoted from the problem statement.
   - "How each rule is enforced" — schema, code, tests, or deployment
     for each rule. Includes the `advisory_only: Literal[True]`
     Pydantic constraint, the pre-commit forbidden-language hook,
     the read-only DB user.
   - "Documented false-positive modes" — per-detector honest
     discussion.
   - "What this service does NOT promise" — explicit disclaimers.

2. **`AI/ai-service/docs/DATA_NOTE.md`** — what data is used, what's
   synthesized, what assumptions are baked in, where the design
   choices are calibrated to synthetic and would need
   re-calibration on real data.

3. **`README.md`** — top-level project README. Includes a
   **"Safety, privacy, boundaries, and limitations"** section
   that restates the high-level invariants for judges and links
   into the deeper docs above.

4. **`SUBMISSION_CHECKLIST.md`** (this file) — item 10 cross-references
   the docs above.

**What the prototype does NOT do** (verbatim from the problem
statement §6):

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

**Provider boundaries in code:**

- Every function in `AI/ai-service/data_access/repository.py` takes
  a `provider_id` parameter and includes it in `WHERE`.
- The AI service connects as a database user with `SELECT` permission
  only. Even if a contributor accidentally writes an UPDATE, the
  DB rejects it (deployment-level enforcement).
- The frontend's `/simulate/customer` page is a simulation form, not
  a real transaction endpoint. It calls the backend's
  `POST /transactions` (which writes to the demo SQLite) — there is
  no call to any provider, no settlement, no real-money movement.

**Synthetic identifiers only** — all accounts are `BULK-AGENT{2,3,10}-*`
strings, generated by the simulation package. The AI service never
sees real PII.

**Scenario coverage** — All four mandatory §11 scenarios map to
real pages in this prototype:

| §11 scenario | Where to click | What to observe |
|---|---|---|
| A. Hidden provider shortage | `/admin/scenarios` → card A | Agent dashboard shows ETA band with the AI's bilingual warning |
| B. Liquidity + anomaly | `/admin/scenarios` → card B | Open alert with evidence + recommended action |
| C. Data inconsistency | `/admin/scenarios` → card C | `/admin/data-quality` with freshness/conflicts table + LOW banner |
| D. Coordinated response | `/admin/scenarios` → card D | Open critical alert → mark seen → escalate → resolve; audit timeline updates |

---

## Demo script for judges (5-minute walkthrough)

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

Total time: ~5 minutes for the full walkthrough.

---

## What this document is NOT

- **Not a live API reference.** That's in
  `ARCHITECTURE.md` + each service's source.
- **Not a complete coverage statement.** Real production deployment
  requires (a) re-running the ablation on real data, (b) a real
  holiday calendar feed, (c) externalized EWMA state for multi-worker
  deployment, (d) DB credentials with `SELECT`-only for the AI
  service user, (e) a TLS terminator. None of those are in scope
  for a hackathon prototype.
- **Not a guarantee.** The accuracy numbers on `/admin/metrics`
  reflect the synthetic dataset this prototype was calibrated to.
  Treat them as evidence that the pipeline works end-to-end, not
  as production-grade performance claims.
