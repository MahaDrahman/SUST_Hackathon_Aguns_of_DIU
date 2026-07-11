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

See [`../chunks/00_INDEX.md`](../chunks/00_INDEX.md). Built phase by phase —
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