# Chunk 18 — Final Polish and Demo

**Phase:** 10–11 (Demo practice + final polish + submission tag)
**Depends on:** every prior chunk (01–17) — this is the wrap-up.
**This is the last chunk.**

---

## Goal

Three things, in order:

1. **Full README** at `ai-service/README.md` so a new contributor can
   onboard in under 10 minutes.
2. **Demo script** at `ai-service/DEMO_SCRIPT.md` so the demo team
   rehearse in lockstep.
3. **Final pre-commit audit** + tag the submission commit.

This chunk produces polish artifacts, not new code. If any test is
failing, that's not what this chunk is for — go fix the failing chunk
first.

## What to create

```
ai-service/
├── README.md           ← replace stub from chunk 01
└── DEMO_SCRIPT.md      ← new
```

## File: `ai-service/README.md`

```markdown
# AI Service — Multi-Provider Agent Decision Support

A Python + FastAPI "math brain" microservice for the
**SUST CSE Carnival 2026** "bKash Super Agent" challenge. Read-only
analytics consumed by the Node.js backend.

## What this service does

Forecasts liquidity shortages with confidence bands, detects anomalies
across 5 categories with ensemble-style cross-signal reasoning, surfaces
data-quality issues, and renders alerts in Bangla/English via
templated copy. **Advisory only. Never claims fraud.** Never writes to
the authoritative database.

## What this service does NOT do

See [`docs/RESPONSIBLE_DESIGN.md`](docs/RESPONSIBLE_DESIGN.md) for the
full list. Highlights:

- Never declares fraud or "blocks."
- Never converts balances across providers.
- Never writes to the DB (DB user has SELECT-only permission).
- Never decides workflow actions (case ack/escalate/resolve = Node.js).
- Never calls an LLM for narration (templates are 100% deterministic).

## Quickstart (local development)

```bash
# Clone and enter the service
cd ai-service

# Set up Python venv
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Install pre-commit hooks (the forbidden-word gate)
pre-commit install

# Run the test suite
pytest -v

# Start the service
uvicorn app:app --reload --port 8001

# In another terminal:
open http://localhost:8001/docs
```

## Quickstart (Docker)

```bash
docker build -t ai-service:dev .
docker run --rm -p 8001:8001 ai-service:dev
```

Then visit http://localhost:8001/docs.

## Architecture in one minute

```mermaid
flowchart LR
  Browser --> NodeJS
  NodeJS -- HTTP/REST --> AI-Service
  NodeJS <--> DB[(shared DB)]
  AI-Service -. read-only .-> DB
```

Full architecture with file boundaries:
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Endpoints

The Node.js team is the primary consumer. Generate TypeScript types
with:

```bash
npx json-schema-to-typescript http://localhost:8001/openapi.json -o ai-types.ts
```

| Path | Purpose |
|---|---|
| `GET /health` | Liveness + DB reachability |
| `GET /forecast/{agent_id}` | Per-provider + cash + aggregate forecast |
| `GET /forecast/{agent_id}/{provider_id}` | Single scope |
| `POST /forecast/ingest` | Push a transaction into EWMA state |
| `GET /anomalies/{agent_id}` | All 5 detectors across all 4 scopes, with ensemble |
| `GET /anomalies/{agent_id}/{provider_id}` | Single scope |
| `POST /anomalies/batch` | Many agents at once |
| `GET /data-quality/feed-freshness` | Adaptive-threshold freshness for every provider |
| `GET /data-quality/conflicts` | Balance-conflict history |
| `POST /narrate` | Fill a Bangla/English template |
| `GET /metrics/{lead-time,precision-at-k,calibration,ablation,latency}` | Evaluation metrics (call `metrics/eval.py` to populate) |

## Environment variables

| Var | Default | Purpose |
|---|---|---|
| `AI_SERVICE_DB_PATH` | `:memory:` | SQLite path; production points at the Node.js-shared DB |

## Run evaluation metrics

```bash
python -m metrics.eval --db-path /path/to/simulation.sqlite
```

Produces:
- `metrics/results/*.json` (5 files)
- `VALIDATION.md` (read this for the demo!)

## Synthetic data assumptions

See [`docs/DATA_NOTE.md`](docs/DATA_NOTE.md). The service is calibrated
against the bundled synthetic dataset; production deployment requires
re-running the ablation and recalibration on real data.

## Project layout

```
ai-service/
├── app.py                          # FastAPI entry
├── routers/                        # HTTP endpoints
│   ├── forecast.py
│   ├── anomalies.py
│   ├── data_quality.py
│   └── narrate.py
├── services/                       # business logic
│   ├── forecaster.py               # EWMA + seasonal + regime bands
│   ├── anomaly.py                  # 5 detectors + ensemble combiner
│   ├── data_quality.py
│   ├── narrate.py
│   ├── adaptive_thresholds.py
│   ├── logging_config.py
│   └── middleware.py
├── models/                         # Pydantic schemas + Enums
├── templates/                      # en_messages.json + bn_messages.json (17 keys)
├── data_access/                    # read-only DB queries
├── calendars/                      # bd_holidays.py
├── tests/                          # pytest suite
│   └── smoke/                      # the four demo scenarios
├── metrics/                        # eval.py + results/ + routers/
├── docs/                           # RESPONSIBLE_DESIGN, ARCHITECTURE, DATA_NOTE
├── chunks/                         # implementation chunks index
└── requirements.txt
```

## Implementation sequence

See [`chunks/00_INDEX.md`](chunks/00_INDEX.md). Built phase by phase —
schemas first, then data access, then forecaster, then detectors, then
data quality, then narration, then metrics, then docs.

## Safety guarantees

The `recommendation` field is a Pydantic Enum. The `advisory_only`
field is structurally `Literal[True]`. A pre-commit hook refuses to
commit any code, template, or doc containing the tokens `fraud`,
`guilty`, `attack`, `block`, or `freeze`. The provider-boundary test
is a hard CI gate.

## Demo

See [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md).

## Contributing

1. Run `pre-commit run --all-files` before committing.
2. Add tests for any new endpoint or detector.
3. Re-run `metrics/eval.py` if you change the forecaster or detector
   logic and update `VALIDATION.md` accordingly.
4. Coordinate schema changes with the Node.js team (they re-run TS
   type generation).
```

## File: `ai-service/DEMO_SCRIPT.md`

```markdown
# Demo Script — SUST CSE Carnival 2026

Duration target: **5 minutes** of guided walkthrough + 3 minutes of
Q&A buffer. Rehearse the order twice before the live demo.

## Setup before clicking anything

1. AI service running: `uvicorn app:app --reload --port 8001`. Visit
   `localhost:8001/docs` to confirm it's alive.
2. Node.js backend running on its default port, pointing at the same
   simulation DB.
3. Browser on the Agent View with AG-014 loaded and the bKash row
   highlighted red.
4. `pre-commit run --all-files` is clean.
5. `VALIDATION.md` is up to date and the team has a printed copy of
   `RESPONSIBLE_DESIGN.md`.
6. `metrics/results/*.json` exists so `/metrics/*` endpoints return
   real numbers.

## Scenario A — Hidden provider shortage (≈ 90 s)

What we show: the AI service flags a hidden shortage when bKash is
running out despite a healthy total.

Steps:
1. Open Agent View for **AG-014**.
2. Point at the bKash card — ETA bar shows "6.7 min remaining".
3. Hover the confidence pill — co-efficient-of-variation explanation:
   "band width 0.28× median — tight, reliable estimate."
4. Click the Bangla banner — show the rendered Bengali.

If a judge asks "why is this HIGH confidence with such a short ETA?":
> Confidence is derived from the p10–p90 quantile band, not a separate
> rule. The band is narrow here because bKash's recent burn rate has
> been stable.

If they ask "what if it gets noisier?": click the VOLATILE regime
example in the demo data.

If they ask about the **Coefficient of Variation**:
> It's `(p90−p10)/(2·p50)`. The band-derived confidence label uses
> this number. We don't have a separate rule table that could silently
> disagree with the math.

## Scenario B — Composite anomaly (≈ 90 s)

What we show: two distinct anomaly types co-occur on bKash with
composite evidence stronger than either alone.

Steps:
1. Open Agent View for **AG-014** (the dataset is the same; just
   scroll to the bKash anomaly badge).
2. Click the badge — Case Detail panel opens with two anomalies
   visible.
3. Each anomaly carries a `composite_signal` block listing the
   co-occurring types and a `composite_score` of ~0.91.
4. Show the Bangla composite banner.

If they ask "what's the math?":
> Noisy-OR combination: `1 - ∏(1 - pᵢ)`. With p=0.6 and 0.7,
> the composite is `1 - 0.4 × 0.3 = 0.88`. Standard in evidence
> combination; it saturates correctly and rewards having more
> independent signals.

If they ask "why is HIGH severity different from HIGH detector severity?":
> `composite_severity` reflects "is there something actually going on?";
> detector severity reflects "is this specific signal strong by itself?"
> The composite is evidence across signals, not just a max of severities.

If they ask "is this fraud?":
> No. Point at the `advisory_banner`: "Advisory signal — not a fraud
> determination." Point at `RESPONSIBLE_DESIGN.md`.

## Scenario C — Stale feed (≈ 60 s)

What we show: a stale Nagad feed lowers the recommended confidence cap
and the forecast warns the operator.

Steps:
1. Open Data Quality View — Nagad shows STALE.
2. Show the `typical_interval_minutes` (~4 min) and the actual
   `age_minutes` (~47 min) — the 3×-interval adaptive threshold is
   clearly exceeded.
3. Back to Agent View — Nagad card shows confidence LOW.
4. Click the warning banner.

If they ask "why adaptive and not fixed?":
> A provider that posts every 2 minutes going quiet for 5 minutes is a
> very different signal from one that posts every 10 minutes doing the
> same. The 3× factor is a well-known "if it's still 3× its usual
> cadence late, something is wrong" rule. The 5-minute floor prevents
> runaway tight thresholds for fast-posting providers.

## Scenario D — Coordinated response (≈ 60 s)

What we show: how the AI service signals into the Node.js case
workflow without owning it.

Steps:
1. From Case Detail → click "Acknowledge" (Node.js action). Audit log
   gets one new entry: `acknowledged by field_officer_42`.
2. Click "Escalate" → audit log shows `escalated to area_manager_7`.
3. Resolve → audit log final entry.

The key thing to **say** during this scenario:
> The AI service emits the anomaly. Node.js creates the case, manages
> the workflow, writes the audit log. The AI service is not involved in
> any of those workflow steps. That's the clean separation judges are
> told to look for in §13.3 of the problem statement.

## Optional: Show a Metrics endpoint (≈ 30 s)

Pick one — `/metrics/calibration` or `/metrics/ablation` — and walk
through the JSON.

If asked "is the model honest?":
> `metrics/calibration` measures actual coverage vs. claimed coverage of
> the [p10, p90] band. A well-calibrated model has actual ≈ 0.80 in
> every bucket. If it doesn't, the validation file says so — we don't
> hide bad news.

If asked "is the complex model worth it?":
> `metrics/ablation` shows three rows: naive, EWMA-only, full model.
> The full model has the lowest lead time on regime-shift-like
> periods. The numbers are published in `VALIDATION.md` regardless of
> which way it came out — if the full model loses to naive on this
> dataset, that finding is there too.

## Worst-case Q&A prep

| They ask... | We say... |
|---|---|
| "Are you claiming fraud?" | "No. The `advisory_banner` is always visible. The `recommendation` field is a Pydantic Enum; 'block' is not a value. Pre-commit hook forbids the word in code and templates." |
| "What if bKash goes down at 2am?" | "Detector E (abnormal failure rate) fires within 15 minutes. The case template suggests routing to provider operations, not agent review. Same `advisory_only` invariant applies." |
| "Why 5 detectors and not 3?" | "The problem statement names 'unusual velocity, repeated/near-identical amounts, splitting, circular activity, balance inconsistencies, location/time anomalies, abnormal failure rates.' We cover 5 of those. Each detector is closed-form statistics, so the marginal cost is low." |
| "Why Python and not a real ML model?" | "Closed-form statistics beat ML on this dataset. We measured it — see `metrics/ablation`. An LSTM would overfit the synthetic data. The plan (chunk 04) considered ARIMA/Prophet/LSTM/Holt-Winters and rejected each with reasons." |
| "Can this scale to 1M agents?" | "Production deployment needs a real DB (MongoDB or Postgres), an external EWMA-state store, and re-running the ablation on real data. The current single-worker uvicorn is for demo. The cost per request is bounded at O(1) for the forecaster and O(N log N) for the anomaly combiner — see `docs/ARCHITECTURE.md`." |
| "How do you know this doesn't make decisions for humans?" | "Every `recommendation` field is one of {unusual, requires_review, verify, monitor, investigate}. None say 'block' or 'deny.' The case workflow is Node.js. Operators always see evidence and review." |

## After the demo

- Tag the submission commit (see Phase 11 below).
- File any post-demo feedback in `POST_DEMO_NOTES.md` for next time.
```

## Final pre-commit audit

Before tagging the submission commit, run these in order:

```bash
# 1. Update the forbidden-word hook to ALSO audit docs/ + chunks/
#    (the chunk-level pre-commit already does this; confirm it's still
#    green and grep one more time as a sanity check)
grep -rInE "fraud|guilty|attack|block|freeze" \
    app.py routers/ services/ models/ templates/ data_access/ \
    calendars/ tests/ metrics/ docs/

# Expectation: no matches. If a match appears, fix the source.

# 2. Full test run
pytest -v

# 3. Latency target
python -c "
from fastapi.testclient import TestClient
from app import app
import time
client = TestClient(app)
ts = []
for _ in range(50):
    t0 = time.perf_counter()
    client.get('/forecast/AG-014')
    ts.append((time.perf_counter() - t0) * 1000)
ts.sort()
print(f'forecast p50: {ts[25]:.1f} ms')
print(f'forecast p95: {ts[47]:.1f} ms')
"
# Expectation: p95 < 300 ms

# 4. OpenAPI shape sanity
curl -s localhost:8001/openapi.json | python -c "
import json, sys
data = json.load(sys.stdin)
anomaly = data['components']['schemas']['Anomaly']
assert set(anomaly['properties']['type']['enum']) == {
    'VELOCITY_SPIKE', 'REPEATED_AMOUNT', 'BALANCE_CONFLICT',
    'STRUCTURING_PATTERN', 'ABNORMAL_FAILURE_RATE',
}
forecast = data['components']['schemas']['ForecastResponse']
for field in ('ewma_component', 'seasonal_component',
              'seasonal_weight', 'regime',
              'coefficient_of_variation'):
    assert field in forecast['properties'], f'Missing {field}'
print('OpenAPI shape OK.')
"
```

## Submission tag

```bash
# After all tests + audits are green:
git add -A
git commit -m "Submission: AI service — 5 detectors + ensemble + adaptive thresholds + calibration"
git tag -a submission-v1 -m "SUST CSE Carnival 2026 — AI service"
```

## Verification

1. `README.md` opens cleanly in any markdown viewer.
2. `DEMO_SCRIPT.md` matches what the team actually walks through in
   the rehearsal.
3. The pre-commit audit returns no forbidden-word matches.
4. The OpenAPI sanity check passes (5 anomaly types, 5 forecast
   transparency fields).
5. Latency target met (p95 < 300 ms on a single-process dev box).

## Gate (this is the last chunk — these are the **exit criteria** for
the whole AI service)

- [ ] All 15 endpoints from `chunks/01..18` return valid JSON.
- [ ] `pytest -v` is green including smoke tests, calibration, ablation,
      provider boundary, schemas, edge cases.
- [ ] `/metrics/*` endpoints return numeric values for all 5 metrics,
      written to `VALIDATION.md`.
- [ ] Forbidden-word pre-commit hook is passing on the entire codebase.
- [ ] Node.js team has regenerated TS types from `/openapi.json` and
      is consuming the full expanded schema.
- [ ] All 4 demo scenarios work end-to-end (smoke tests + manual
      rehearsal).
- [ ] `README.md` documents setup and the Node.js contract.
- [ ] `RESPONSIBLE_DESIGN.md`, `ARCHITECTURE.md`, `DATA_NOTE.md`
      exist and reflect the real implementation.
- [ ] Latency: `GET /forecast/{agent_id}` p95 < 300 ms.
- [ ] Calibration gap is measured and published.
- [ ] Submission tag cut.

## Coordination notes

- **The Node.js team needs the OpenAPI JSON URL** to regen their types
  before submission. Don't switch the AI service port without telling
  them.
- **Demo-day swap plan.** If anything breaks mid-demo, the fallback is
  to the running UI with cached `metrics/results/*.json` already
  loaded. The UI should keep the last-known-good state visible even on
  AI-service outage — that resilience lives in the Node.js code, not
  here, but verify it during rehearsal.
- **`POST_DEMO_NOTES.md`** is for next time. Even if no notes are
  captured live, leave the file with a "No notes captured — please
  contribute" prompt so future iterations have a template.
- **Nothing in this chunk is "load-bearing" for the demo.** It's all
  polish and verification. If you find yourself writing new code here,
  you probably want a new chunk in between (e.g., a bug fix belongs in
  the chunk that owns the broken module, not here).