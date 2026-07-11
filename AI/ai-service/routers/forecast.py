"""Forecast endpoints — refined plan §9.2 + §3.

All endpoints return models.schemas.* responses. Provider isolation is
inherited from data_access/feed_last_update and friends (chunk 03) — this
router never reads across providers except via forecaster.all_providers_
feed_freshness.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from data_access import connection as db_connection
from models.enums import ConfidenceEnum, ProviderEnum, RegimeEnum
from models.schemas import (
    ForecastResponse,
    MultiForecastResponse,
)
from services import forecaster


router = APIRouter(prefix="/forecast", tags=["forecast"])


# -----------------------------
# Helpers
# -----------------------------
def _get_provider_or_400(provider: str) -> ProviderEnum:
    """Accept "bkash" / "nagad" / "rocket" / "cash" (case-insensitive)."""
    try:
        return ProviderEnum(provider.lower())
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown provider '{provider}'. Valid: "
            f"{[p.value for p in ProviderEnum]}",
        )


def _resolve_provider_scopes(provider: Optional[ProviderEnum]) -> List[ProviderEnum]:
    """None => all four scopes (the aggregate endpoint)."""
    if provider is None:
        return list(ProviderEnum)
    return [provider]


def _compute_overall_warning(forecasts: List[ForecastResponse]) -> Optional[str]:
    """Any forecast with HIGH severity ETA -> overall warning text."""
    urgent = [f for f in forecasts if f.eta_minutes is not None and f.eta_minutes < 60]
    if not urgent:
        return None
    providers = ", ".join(f.provider_id.value for f in urgent if f.provider_id)
    return f"urgent: {providers} ETA < 60 min"


def _to_forecast_response(d: dict) -> ForecastResponse:
    """Pydantic validates every field — extra defensive boundary."""
    return ForecastResponse.model_validate(d)


def _confidence_rank(c: ConfidenceEnum) -> int:
    return [
        ConfidenceEnum.HIGH,
        ConfidenceEnum.MEDIUM,
        ConfidenceEnum.LOW,
        ConfidenceEnum.UNKNOWN,
    ].index(c)


def _layer_real_feed_status(
    forecasts: List[ForecastResponse],
    conn,
) -> List[ForecastResponse]:
    """Re-issue confidence with the REAL feed_status (from chunk 11).

    Until chunk 11 lands, this is a no-op. The signature is stable so the
    router does not change when chunk 11 lands — only this function body.
    """
    # Lazy import to break the chunk 05 ↔ chunk 11 dependency.
    try:
        from services import data_quality  # chunk 11  # noqa: F401

        statuses = data_quality.all_provider_feed_statuses(conn)  # type: ignore[attr-defined]
    except (ImportError, AttributeError):
        return forecasts

    out = []
    for f in forecasts:
        if f.provider_id is None:
            out.append(f)
            continue
        status = statuses.get(f.provider_id.value, "FRESH")
        new_conf = forecaster.compute_confidence(
            cv=f.coefficient_of_variation,
            tx_count=0,
            feed_status=status,
            regime=RegimeEnum(f.regime),
            is_off_hours=f.computed_at.hour in forecaster.OFF_HOURS,
        )
        # Only downgrade, never upgrade (the original pass used FRESH).
        if _confidence_rank(new_conf) > _confidence_rank(ConfidenceEnum(f.confidence)):
            pass  # don't upgrade — leave f as-is
        elif new_conf != ConfidenceEnum(f.confidence):
            f = f.model_copy(update={"confidence": new_conf.value})
        out.append(f)
    return out


# -----------------------------
# Endpoints
# -----------------------------
@router.get(
    "/{agent_id}",
    response_model=MultiForecastResponse,
    summary="Forecasts for all four scopes (3 providers + cash) plus aggregate warning.",
)
def forecast_all(
    agent_id: str,
    demand_mult: float = Query(1.0, ge=0.1, le=10.0),
    demand_mult_provider: Optional[str] = Query(
        None,
        description="Comma-separated 'provider:multiplier' pairs, "
        "e.g. 'bkash:2.5,nagad:1.0'. Takes precedence over demand_mult.",
    ),
    conn=Depends(db_connection.get_connection),
):
    forecasts: List[ForecastResponse] = []
    total_balance = 0.0

    for pid in _resolve_provider_scopes(None):
        raw = forecaster.project_eta(
            conn,
            agent_id,
            pid,
            scope="provider",
            demand_mult=demand_mult,
            demand_mult_provider=demand_mult_provider,
        )
        if pid == ProviderEnum.CASH:
            raw["scope"] = "cash"
            raw["provider_id"] = None
        fr = _to_forecast_response(raw)
        forecasts.append(fr)
        total_balance += fr.current_balance

    forecasts = _layer_real_feed_status(forecasts, conn)

    return MultiForecastResponse(
        agent_id=agent_id,
        forecasts=forecasts,
        total_balance=total_balance,
        aggregate_warning=_compute_overall_warning(forecasts),
    )


@router.get(
    "/{agent_id}/{provider_id}",
    response_model=ForecastResponse,
    summary="Single-scope forecast (one provider or 'cash').",
)
def forecast_one(
    agent_id: str,
    provider_id: str,
    demand_mult: float = Query(1.0, ge=0.1, le=10.0),
    demand_mult_provider: Optional[str] = Query(None),
    conn=Depends(db_connection.get_connection),
):
    pid = _get_provider_or_400(provider_id)
    scope = "cash" if pid == ProviderEnum.CASH else "provider"
    raw = forecaster.project_eta(
        conn,
        agent_id,
        pid,
        scope=scope,
        demand_mult=demand_mult,
        demand_mult_provider=demand_mult_provider,
    )
    fr = _to_forecast_response(raw)
    (fr,) = _layer_real_feed_status([fr], conn)
    return fr


@router.post(
    "/ingest",
    summary="Push a single transaction through the EWMA. "
    "Called by Node.js after every transaction write to keep the "
    "model state current.",
)
def ingest_single(
    agent_id: str,
    provider_id: ProviderEnum,
    amount_signed: float,
    ts: Optional[datetime] = None,
):
    """Body example:
    POST /forecast/ingest?agent_id=AG-014&provider_id=bkash&amount_signed=600
    """
    ts = ts or datetime.now(timezone.utc)
    new_rate = forecaster.update_ewma(agent_id, provider_id, amount_signed, ts)
    return {"new_ewma_rate_bdt_per_min": new_rate}
