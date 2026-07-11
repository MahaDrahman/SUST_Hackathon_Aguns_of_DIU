"""Pydantic models — the AI service HTTP contract.

This file is the SINGLE SOURCE OF TRUTH for the Node.js ↔ AI service
contract. After any edit, the Node.js team re-runs:

    npx json-schema-to-typescript http://localhost:8001/openapi.json \
        -o ai-types.ts

to refresh their TS types.

Cross-references:
- ForecastResponse fields         — refined plan §3.9
- Anomaly + CompositeSignal       — refined plan §4.8
- ProviderFeedStatus              — refined plan §5.3
"""

from datetime import datetime
from typing import Annotated, Any, Dict, List, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field


# ---------------------------------------------------------------------------
# Aware-datetime helper — rejects naive datetimes per design rule 5.
# Uses Annotated so the OpenAPI JSON schema still emits
# {"type": "string", "format": "date-time"} — the extra validator is
# invisible to consumers.
# ---------------------------------------------------------------------------


def _validate_aware_dt(v: Optional[datetime]) -> Optional[datetime]:
    """Reject naive datetimes; accept None for Optional fields."""
    if v is None:
        return v
    if isinstance(v, datetime) and v.tzinfo is None:
        raise ValueError(
            "Datetime must be timezone-aware. "
            'Use a UTC-offset string ("2026-01-01T00:00:00Z") '
            "or a datetime with tzinfo=timezone.utc."
        )
    return v


AwareDatetime = Annotated[datetime, BeforeValidator(_validate_aware_dt)]


from .enums import (  # noqa: E402 — split import groups for clarity
    AnomalyTypeEnum,
    ConfidenceEnum,
    FeedStatusEnum,
    FollowupActionEnum,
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
    vars: Dict[str, Any] = Field(
        default_factory=dict,
        description="template variables",
    )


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
    current_balance: float = Field(
        ...,
        ge=0.0,
        description="Clamped to 0; negative upstream values are warned, not propagated.",
    )
    burn_rate_bdt_per_min: float
    ewma_component: float
    seasonal_component: Optional[float] = Field(
        None,
        description="null if no seasonal history yet for this hour/day-type bucket.",
    )
    seasonal_weight: float = Field(0.0, ge=0.0, le=0.6)
    regime: RegimeEnum
    eta_minutes: Optional[float]
    eta_p10_minutes: Optional[float]
    eta_p50_minutes: Optional[float]
    eta_p90_minutes: Optional[float]
    confidence: ConfidenceEnum
    confidence_reason: str
    coefficient_of_variation: Optional[float] = Field(
        None,
        description="Band-derived CV — the actual number behind confidence.",
    )
    warning: Optional[str]
    demand_multiplier: float = 1.0
    window_minutes: int = 120  # retained for back-compat / display
    computed_at: AwareDatetime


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
    ts: AwareDatetime
    account_hash: str


class CompositeSignal(BaseModel):
    """Added by combine_anomalies (chunk 09). Never required on a single
    anomaly — only present when 2+ distinct anomaly types co-occur."""

    co_occurring_types: List[AnomalyTypeEnum]
    composite_score: float = Field(..., ge=0.0, le=1.0)
    composite_severity: SeverityEnum  # MEDIUM or HIGH in practice
    explanation_en: str
    explanation_bn: str


class AnomalyEvidence(BaseModel):
    transactions: List[TxRef] = Field(default_factory=list)
    extra: Dict[str, Any] = Field(
        default_factory=dict,
        description="Type-specific (z_score, amount_bucket, diff_pct, "
        "structuring total/avg, failure ratio, etc.)",
    )


class Anomaly(BaseModel):
    anomaly_id: str
    agent_id: str
    provider_id: ProviderEnum
    type: AnomalyTypeEnum
    severity: SeverityEnum
    score: float = Field(..., ge=0.0, le=1.0)
    threshold_used: float = Field(
        ...,
        description="The actual threshold applied — adaptive per entity; "
        "transparency for the evidence panel.",
    )
    evidence: AnomalyEvidence
    explanation_en: str
    explanation_bn: str
    recommendation: RecommendationEnum
    advisory_only: Literal[True] = True  # ← structurally cannot be False
    composite_signal: Optional[CompositeSignal] = None
    detected_at: AwareDatetime
    # Augmentation: optional bilingual narrative + workflow action that
    # tells the operator what to do next. Added by the anomaly router
    # after the ensemble combines; older clients that ignore unknown
    # fields continue to work.
    advisory: Optional["AnomalyAdvisory"] = None


class AnomalyListResponse(BaseModel):
    agent_id: str
    anomalies: List[Anomaly]


class BilingualText(BaseModel):
    """Tiny bilingual text container used by the advisory block.

    Kept as its own model so it can be reused for narrative and
    followup fields consistently.
    """

    en: str = ""
    bn: str = ""


class FollowupAction(BaseModel):
    """Workflow-action unit attached to each anomaly.

    Distinct from ``recommendation``: the *recommendation* is the soft
    advisory tone (e.g., "requires_review"); the *followup action* is
    the concrete workflow verb (e.g., "escalate to area manager").
    """

    action: FollowupActionEnum
    label: BilingualText
    instructions: BilingualText
    estimated_response_minutes: Optional[int] = None


class AnomalyAdvisory(BaseModel):
    """Augmented bilingual advisory unit attached to each anomaly.

    Populated server-side by ``services/response_map.lookup`` after the
    ensemble combines. Optional on ``Anomaly`` so older clients that
    ignore unknown fields continue to work.
    """

    narrative: BilingualText
    followup: FollowupAction


class AnomalyBatchRequest(BaseModel):
    agent_ids: List[str]


class AnomalyBatchResponse(BaseModel):
    results: Dict[str, AnomalyListResponse]


# -----------------------------
# Data quality responses (refined plan §5.3)
# -----------------------------


class ProviderFeedStatus(BaseModel):
    provider_id: ProviderEnum
    last_update_ts: Optional[AwareDatetime]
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
    detected_at: AwareDatetime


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
    claimed_coverage: float  # typically 0.80 (p10–p90)
    actual_coverage: float  # fraction of outcomes that fell in [p10,p90]
    gap: float  # |claimed - actual|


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


# -----------------------------
# Phase-7: adaptive thresholds (outcomes → calibration)
# -----------------------------


class OutcomeIn(BaseModel):
    """Body of POST /outcomes — a human-decided outcome for one anomaly.

    ``anomaly_id`` matches the AI service's ``Anomaly.anomaly_id`` field.
    The optional meta fields are denormalized at write time so the
    calibration step doesn't need to rejoin back to the alert table.
    """

    anomaly_id: str
    outcome: Literal["confirmed", "false_positive", "inconclusive"]
    decided_by: Optional[str] = None
    decided_at: Optional[AwareDatetime] = None
    agent_id: Optional[str] = None
    provider_id: Optional[ProviderEnum] = None
    ai_type: Optional[str] = None
    ai_score: Optional[float] = None
    ai_version: Optional[str] = None


class OutcomeAck(BaseModel):
    ok: bool
    recomputed: bool
    total_outcomes_30d: int


class DetectorOutcomes(BaseModel):
    """30-day outcome counts for one detector."""

    detector: str
    confirmed: int
    false_positive: int
    inconclusive: int
    total: int
    precision_at_10: Optional[float] = None  # None when total < 10
    multiplier: float = 1.0


class AutoCalibrationResponse(BaseModel):
    """GET /metrics/auto-calibration — used by the admin dashboard.

    Named to disambiguate from the forecast-coverage
    ``CalibrationResponse`` (chunk 13). Different shape: this one
    reports analyst-decided anomaly precision + the multipliers the
    tuner is currently applying, while the chunk-13 one reports the
    p10-p90 coverage gap on the forecaster.

    ``outcomes_30d`` is a list (not a dict) so the JSON keeps detector
    ordering stable for the table render."""

    outcomes_30d: List[DetectorOutcomes]
    active_thresholds: Dict[str, float]
    last_recomputed_at: Optional[AwareDatetime] = None
    auto_tuning_active: bool
    total_outcomes: int
