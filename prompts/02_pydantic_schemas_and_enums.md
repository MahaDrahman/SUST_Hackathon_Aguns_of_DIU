# Chunk 02 — Pydantic Schemas and Enums

**Phase:** 1 (Contract-first)
**Depends on:** chunk 01
**Blocks:** every router and service chunk (chunks 04–13) needs a typed schema
to return. This is the **single source of truth** for the Node.js contract
that the team will generate TS types from via `/openapi.json`.

---

## Goal

Define **all** response and request models in `models/schemas.py` and
`models/enums.py` before any logic. The schemas encode:

1. The new fields added in the refined plan (refined plan §3.9, §4.8, §5.3).
2. Safety invariants (`advisory_only: Literal[True] = True`,
   `recommendation` is an Enum).
3. The full five-detector anomaly type union.
4. Bangla/English explanation strings as required fields on every anomaly.

## Design rules

These are non-negotiable. Every chunk from 04 onward depends on them.

### Rule 1 — Schemas are the source of truth

All endpoints must return Pydantic models (or use `response_model=` to
declare them). No endpoint returns a raw dict. Node.js generates TypeScript
types from `GET /openapi.json`.

### Rule 2 — Safety invariants are structural

```python
recommendation: RecommendationEnum     # cannot be a free string
advisory_only: Literal[True] = True       # literally cannot be False
severity: SeverityEnum                   # LOW | MEDIUM | HIGH only
confidence: ConfidenceEnum               # HIGH | MEDIUM | LOW | UNKNOWN
recommendation: never includes "block" or "freeze" values
```

### Rule 3 — Provider is `bkash | nagad | rocket | cash` and nothing else

The hackathon universe has exactly these four scopes. The enum encodes this
so misspelled provider IDs in queries are caught at the schema layer, not at
runtime.

### Rule 4 — Composability

Each anomaly must be independently valid (no required field refers to a
sibling anomaly). Composite signals are nested under `composite_signal`
marked `Optional`. Same for forecasts: each `(scope, provider_id)` pair is a
valid standalone response, never a payload that only makes sense in
aggregate.

### Rule 5 — Display-friendly timestamps

All timestamps are ISO-8601 with `tzinfo=UTC`. Frontend renders in Asia/Dhaka.
Don't bake timezone conversion into the schema — let the frontend localize.

## File: `models/enums.py`

```python
"""All Enums used across the AI service.

Why a dedicated file: keeping Enum definitions in one place makes the
forbidden-word pre-commit hook easier to audit and lets the Node.js team
generate a single TS enum block from OpenAPI.
"""
from enum import Enum


class ProviderEnum(str, Enum):
    BKASH = "bkash"
    NAGAD = "nagad"
    ROCKET = "rocket"
    CASH = "cash"  # shared physical drawer


class ConfidenceEnum(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class SeverityEnum(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ScopeEnum(str, Enum):
    PROVIDER = "provider"
    CASH = "cash"
    AGGREGATE = "aggregate"


class RegimeEnum(str, Enum):
    NORMAL = "NORMAL"
    VOLATILE = "VOLATILE"


class FeedStatusEnum(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class AnomalyTypeEnum(str, Enum):
    VELOCITY_SPIKE = "VELOCITY_SPIKE"
    REPEATED_AMOUNT = "REPEATED_AMOUNT"
    BALANCE_CONFLICT = "BALANCE_CONFLICT"
    STRUCTURING_PATTERN = "STRUCTURING_PATTERN"        # NEW in refined plan
    ABNORMAL_FAILURE_RATE = "ABNORMAL_FAILURE_RATE"  # NEW in refined plan


# The five allowed recommendation values. Each is soft — no "block", no
# "freeze", no "fraud". The strings are checked at template-substitute time
# as well, but the Enum is the schema-level guarantee.
class RecommendationEnum(str, Enum):
    UNUSUAL = "unusual"
    REQUIRES_REVIEW = "requires_review"
    VERIFY = "verify"
    MONITOR = "monitor"
    INVESTIGATE = "investigate"
```

## File: `models/schemas.py`

This is the full file. Every endpoint from chunks 04–13 returns one of these.
Keep all field types exact (no `Any`).

```python
"""Pydantic models — the AI service HTTP contract.

This file is the SINGLE SOURCE OF TRUTH for the Node.js ↔ AI service
contract. After any edit, the Node.js team re-runs:

    npx json-schema-to-typescript http://localhost:8001/openapi.json \\
        -o ai-types.ts

to refresh their TS types.

Cross-references:
- ForecastResponse fields         — refined plan §3.9
- Anomaly + CompositeSignal       — refined plan §4.8
- ProviderFeedStatus              — refined plan §5.3
"""
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from .enums import (
    AnomalyTypeEnum,
    ConfidenceEnum,
    FeedStatusEnum,
    ProviderEnum,
    RecommendationEnum,
    RegimeEnum,
    ScopeEnum,
    SeverityEnum,
)


# -----------------------------
# Request models
# -----------------------------

class NarrateRequest(BaseModel):
    template_key: str = Field(..., description="e.g. 'forecast_warning_provider'")
    vars: Dict[str, Any] = Field(default_factory=dict,
                                 description="template variables")


class ForecastQuery(BaseModel):
    """Query parameters for /forecast.

    demand_mult_provider takes precedence over demand_mult if both are
    present.
    """
    demand_mult: float = Field(1.0, ge=0.1, le=10.0)
    # Format: "bkash:2.5,nagad:1.0,rocket:1.0"  (comma-separated k:v)
    demand_mult_provider: Optional[str] = None


# -----------------------------
# Forecast responses (refined plan §3.9)
# -----------------------------

class ForecastResponse(BaseModel):
    agent_id: str
    scope: ScopeEnum
    provider_id: Optional[ProviderEnum] = None
    current_balance: float = Field(..., ge=0.0,
                                   description="Clamped to 0; negative upstream values are warned, not propagated.")
    burn_rate_bdt_per_min: float
    ewma_component: float
    seasonal_component: Optional[float] = Field(None,
                                                description="null if no seasonal history yet for this hour/day-type bucket.")
    seasonal_weight: float = Field(0.0, ge=0.0, le=0.6)
    regime: RegimeEnum
    eta_minutes: Optional[float]
    eta_p10_minutes: Optional[float]
    eta_p50_minutes: Optional[float]
    eta_p90_minutes: Optional[float]
    confidence: ConfidenceEnum
    confidence_reason: str
    coefficient_of_variation: Optional[float] = Field(None,
                                                      description="Band-derived CV — the actual number behind confidence.")
    warning: Optional[str]
    demand_multiplier: float = 1.0
    window_minutes: int = 120   # retained for back-compat / display
    computed_at: datetime


class MultiForecastResponse(BaseModel):
    """Returned by /forecast/{agent_id} — one ForecastResponse per scope."""
    agent_id: str
    forecasts: List[ForecastResponse]
    total_balance: float
    aggregate_warning: Optional[str]


# -----------------------------
# Anomaly responses (refined plan §4.8)
# -----------------------------

class TxRef(BaseModel):
    tx_id: str
    amount: float
    ts: datetime
    account_hash: str


class CompositeSignal(BaseModel):
    """Added by combine_anomalies (chunk 09). Never required on a single
    anomaly — only present when 2+ distinct anomaly types co-occur."""
    co_occurring_types: List[AnomalyTypeEnum]
    composite_score: float = Field(..., ge=0.0, le=1.0)
    composite_severity: SeverityEnum   # MEDIUM or HIGH in practice
    explanation_en: str
    explanation_bn: str


class AnomalyEvidence(BaseModel):
    transactions: List[TxRef] = Field(default_factory=list)
    extra: Dict[str, Any] = Field(default_factory=dict,
                                  description="Type-specific (z_score, amount_bucket, diff_pct, "
                                              "structuring total/avg, failure ratio, etc.)")


class Anomaly(BaseModel):
    anomaly_id: str
    agent_id: str
    provider_id: ProviderEnum
    type: AnomalyTypeEnum
    severity: SeverityEnum
    score: float = Field(..., ge=0.0, le=1.0)
    threshold_used: float = Field(...,
                                  description="The actual threshold applied — adaptive per entity; "
                                              "transparency for the evidence panel.")
    evidence: AnomalyEvidence
    explanation_en: str
    explanation_bn: str
    recommendation: RecommendationEnum
    advisory_only: Literal[True] = True       # ← structurally cannot be False
    composite_signal: Optional[CompositeSignal] = None
    detected_at: datetime


class AnomalyListResponse(BaseModel):
    agent_id: str
    anomalies: List[Anomaly]


class AnomalyBatchRequest(BaseModel):
    agent_ids: List[str]


class AnomalyBatchResponse(BaseModel):
    results: Dict[str, AnomalyListResponse]


# -----------------------------
# Data quality responses (refined plan §5.3)
# -----------------------------

class ProviderFeedStatus(BaseModel):
    provider_id: ProviderEnum
    last_update_ts: Optional[datetime]
    age_minutes: Optional[float]
    typical_interval_minutes: Optional[float]
    stale_threshold_minutes: float
    status: FeedStatusEnum


class DataQualityFeedFreshnessResponse(BaseModel):
    providers: Dict[ProviderEnum, ProviderFeedStatus]
    recommended_confidence_cap: ConfidenceEnum


class BalanceConflictEntry(BaseModel):
    agent_id: str
    provider_id: ProviderEnum
    expected_balance: float
    reported_balance: float
    diff_pct: float
    last_5_tx_ids: List[str]
    detected_at: datetime


class DataQualityConflictsResponse(BaseModel):
    conflicts: List[BalanceConflictEntry]


# -----------------------------
# Narration responses (chunk 12)
# -----------------------------

class NarrateResponse(BaseModel):
    template_key: str
    en: str
    bn: str


# -----------------------------
# Health
# -----------------------------

class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    db_reachable: bool
    known_providers: List[ProviderEnum]


# -----------------------------
# Metrics responses (chunk 13)
# -----------------------------

class LeadTimeResponse(BaseModel):
    mean_minutes: float
    p50_minutes: float
    p90_minutes: float
    n_shortage_events: int


class PrecisionAtKResponse(BaseModel):
    k: int
    combined_precision_at_k: float
    combined_recall: float
    per_detector: Dict[AnomalyTypeEnum, Dict[str, float]]
    # ↑ e.g. {"VELOCITY_SPIKE": {"precision_at_k": 0.85, "recall": 0.90}}


class CalibrationBucket(BaseModel):
    bucket: ConfidenceEnum
    n_forecasts: int
    claimed_coverage: float       # typically 0.80 (p10–p90)
    actual_coverage: float        # fraction of outcomes that fell in [p10,p90]
    gap: float                    # |claimed - actual|


class CalibrationResponse(BaseModel):
    buckets: List[CalibrationBucket]
    notes: str


class AblationRow(BaseModel):
    model_name: Literal[
        "naive_tumbling_mean",
        "ewma_only",
        "full_model",
    ]
    description: str
    lead_time_mean_minutes: float
    lead_time_p90_minutes: float
    calibration_gap_high: float
    calibration_gap_medium: float


class AblationResponse(BaseModel):
    rows: List[AblationRow]


class LatencyResponse(BaseModel):
    n_requests: int
    forecast_p50_ms: float
    forecast_p95_ms: float
    anomalies_p50_ms: float
    anomalies_p95_ms: float


# -----------------------------
# Error envelope
# -----------------------------

class ErrorResponse(BaseModel):
    error: str
    code: str
    detail: Optional[str] = None
```

## Mounting on the FastAPI app

Replace `app.py` with this. Every router from later chunks gets included
here, even ones that 501 for now — the OpenAPI doc lists the full surface.

```python
# app.py
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from models.schemas import HealthResponse
from models.enums import ProviderEnum

app = FastAPI(
    title="AI Service — Multi-Provider Agent Decision Support",
    version="0.2.0",
    description=(
        "Read-only analytics microservice for the multi-provider 'super agent' "
        "decision-support prototype. See chunks/00_INDEX.md for build order."
    ),
)


# Routers are added incrementally across chunks. Until then each route
# returns 501 — but they appear in /openapi.json so the Node.js team can
# see the contract taking shape.
@app.get("/health", response_model=HealthResponse, tags=["meta"])
def health():
    return HealthResponse(
        status="ok",
        version="0.2.0",
        db_reachable=True,
        known_providers=[ProviderEnum.BKASH, ProviderEnum.NAGAD,
                          ProviderEnum.ROCKET, ProviderEnum.CASH],
    )


@app.get("/forecast/{agent_id}", tags=["forecast"])
def forecast_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)
# ↑ replaced in chunk 05

# Stubs for the rest of the routers...
```

**Do this in chunks.** Mount `routers/forecast.py` in chunk 05,
`routers/anomalies.py` in chunk 10, etc. Until each chunk's mount lands, the
placeholder in `app.py` keeps the OpenAPI shape honest.

## Verification

After implementing:

1. `uvicorn app:app` starts.
2. `GET /openapi.json` returns a JSON document that includes every model
   in this chunk.
3. `GET /docs` renders Swagger UI with all models listed.
4. `python -c "from models.schemas import Anomaly; a = Anomaly(
       anomaly_id='X', agent_id='Y', provider_id='bkash',
       type='VELOCITY_SPIKE', severity='HIGH', score=0.5,
       threshold_used=3.0, evidence={}, explanation_en='t',
       explanation_bn='t', recommendation='monitor', detected_at='2026-01-01T00:00:00Z'
   )"` succeeds — proves the `advisory_only: Literal[True]` invariant
   holds by default.
5. Same construction but with `advisory_only=False` **fails** with a
   validation error. (Write this as a quick sanity test in `tests/
   test_schemas.py`.)
6. `grep -rE "fraud|guilty|attack|block|freeze" models/` returns no
   matches. The pre-commit hook is also still happy.

## Gate (must all be green before chunk 03)

- [ ] Every model above exists in `models/schemas.py` with the exact
      fields and types.
- [ ] Every Enum above exists in `models/enums.py`.
- [ ] `/openapi.json` lists all of them.
- [ ] `test_schemas.py` covers (a) Anomaly construction succeeds by
      default, (b) `advisory_only=False` is rejected, (c)
      `recommendation='block'` is rejected (the value, not just the word
      in code), (d) timestamps reject naive datetimes, (e) each Enum value
      round-trips through JSON.
- [ ] `pre-commit run --all-files` passes.
- [ ] The Node.js team can `npx json-schema-to-typescript` the URL and
      produce TS types containing all five `AnomalyType` members (even
      before detectors are implemented).

## Coordination notes

- **Schema changes are breaking.** When chunks 04–13 add a field, add it
  here in the same commit. Coordinate with the Node.js side if a field
  addition breaks their existing call sites (in practice it is almost
  always purely additive — Pydantic `Optional` defaults keep old callers
  green).
- **`provider_id` type** — `ProviderEnum` (a string Enum). This is
  deliberate; Pydantic serializes enum members to their string value, which
  matches what the Node.js DB stores. Don't change to int or to a free
  string.
- **`advisory_only` and `recommendation`** — the safety backbone. Never
  refactor these into strings. Never `cast`. Never `Any`. The whole reason
  this chunk exists before any logic is to lock the safety invariants down
  before they can be accidentally loosened.
