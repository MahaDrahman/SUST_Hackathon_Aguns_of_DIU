"""Hybrid forecaster — Prophet baseline + EWMA residual correction.

This is the public surface for the forecasting subsystem. It combines:
  - Prophet seasonal baseline (warm path)
  - Naive 24h-lag predictor (cold path)
  - EWMA residual correction (hybrid path)
  - Confidence calibration

Usage:
    from services.forecaster import forecast
    result = forecast(conn, agent_id="AG-014", provider_id="bkash",
                      current_balance=20000.0)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

from data_access.repository import load_hourly_drain_history
from models.enums import ConfidenceEnum, ProviderEnum, RegimeEnum, ScopeEnum
from models.schemas import ForecastResponse
from services import forecaster_state
from services.confidence import label_from_band
from services.naive_baseline import naive_forecast_minutes_remaining, naive_predict

logger = logging.getLogger(__name__)

CACHE_DIR = Path(__file__).resolve().parent.parent / "models_cache"

# Prophet needs >=7 days (168 hourly points) for weekly seasonality
WARM_THRESHOLD = 168

# Safety threshold for ETA calculation (BDT)
SAFETY_THRESHOLD = 5_000.0

# EWMA decay for multi-hour forecasts
EWMA_DECAY = 0.8


def _parse_history(raw: List[Dict]) -> pd.DataFrame:
    """Convert repository dicts [{'ds': str, 'y': float}] → DataFrame."""
    if not raw:
        return pd.DataFrame(columns=["ds", "y"])
    df = pd.DataFrame(raw)
    df["ds"] = pd.to_datetime(df["ds"])
    df["y"] = df["y"].astype(float)
    return df.sort_values("ds").reset_index(drop=True)


def _resolve_demand_mult(
    query_demand_mult: float,
    provider_id: str,
    demand_mult_provider: Optional[str] = None,
) -> float:
    """Resolve demand multiplier from query params."""
    if demand_mult_provider:
        for part in demand_mult_provider.split(","):
            if ":" in part:
                k, v = part.split(":", 1)
                if k.strip() == provider_id:
                    try:
                        return float(v.strip())
                    except ValueError:
                        pass
    return query_demand_mult


def _regime_from_cv(cv: float) -> RegimeEnum:
    if cv < 0.25:
        return RegimeEnum.NORMAL
    else:
        return RegimeEnum.VOLATILE


def _confidence_from_cv(cv: float) -> ConfidenceEnum:
    if cv < 0.20:
        return ConfidenceEnum.HIGH
    elif cv < 0.40:
        return ConfidenceEnum.MEDIUM
    else:
        return ConfidenceEnum.LOW


def forecast(
    conn,
    *,
    agent_id: str,
    provider_id: str,
    current_balance: float,
    demand_mult: float = 1.0,
    demand_mult_provider: Optional[str] = None,
    periods_hours: int = 6,
) -> ForecastResponse:
    """Generate a hybrid forecast for (agent, provider).

    1. Load hourly drain history from DB
    2. If <WARM_THRESHOLD points: naive cold-start
    3. If cached Prophet model exists: warm hybrid (Prophet + EWMA correction)
    4. If no cached model but enough data: schedule background fit, return naive
    5. Fill ForecastResponse schema fields
    """
    resolved_mult = _resolve_demand_mult(demand_mult, provider_id, demand_mult_provider)
    now = datetime.now(timezone.utc)

    # Load history
    raw = load_hourly_drain_history(conn, agent_id, provider_id, hours=720)
    history = _parse_history(raw)

    if len(history) < 24:
        # Very sparse — cannot do anything useful
        return _empty_response(
            agent_id=agent_id,
            provider_id=provider_id,
            current_balance=current_balance,
            demand_multiplier=resolved_mult,
            now=now,
            warning="Insufficient transaction history for any forecast.",
        )

    # Check cache status
    status = forecaster_state.get(agent_id, provider_id)

    if status.state == "warm" and len(history) >= WARM_THRESHOLD:
        return _warm_forecast(
            agent_id=agent_id,
            provider_id=provider_id,
            history=history,
            current_balance=current_balance,
            demand_multiplier=resolved_mult,
            periods_hours=periods_hours,
            now=now,
        )

    # Cold path — naive but schedule a background fit
    if len(history) >= WARM_THRESHOLD and not forecaster_state.is_pending(
        agent_id, provider_id
    ):
        _schedule_fit(agent_id, provider_id, history)

    return _cold_forecast(
        agent_id=agent_id,
        provider_id=provider_id,
        history=history,
        current_balance=current_balance,
        demand_multiplier=resolved_mult,
        now=now,
    )


def _schedule_fit(agent_id: str, provider_id: str, history: pd.DataFrame) -> None:
    """Schedule a background Prophet fit."""

    def _loader(aid: str, pid: str) -> pd.DataFrame:
        return history  # already loaded

    forecaster_state.schedule_background_fit(
        agent_id=agent_id,
        provider_id=provider_id,
        history_loader=_loader,
        cache_dir=CACHE_DIR,
    )


def _warm_forecast(
    *,
    agent_id: str,
    provider_id: str,
    history: pd.DataFrame,
    current_balance: float,
    demand_multiplier: float,
    periods_hours: int,
    now: datetime,
) -> ForecastResponse:
    """Warm path: Prophet + EWMA residual correction."""
    from services.prophet_fit import (
        fit_or_load,
        predict_future,
        compute_in_sample_residuals,
    )

    fit = fit_or_load(
        agent_id=agent_id,
        provider_id=provider_id,
        history=history,
        cache_dir=CACHE_DIR,
    )

    # Prophet forecast for next N hours
    prophet_forecast = predict_future(fit, periods_hours=periods_hours)

    # In-sample residuals for EWMA correction
    residuals = compute_in_sample_residuals(fit, history)
    ewma_offset = float(residuals.ewm(alpha=0.3).mean().iloc[-1])

    # Hybrid: Prophet + decaying EWMA correction
    seasonal_weight = min(0.6, max(0.0, 0.3))  # default; could be tuned
    prophet_yhats = prophet_forecast["yhat"].values
    prophet_p10 = prophet_forecast["yhat_lower"].values
    prophet_p90 = prophet_forecast["yhat_upper"].values

    # Apply EWMA correction with decay
    corrected_yhats = []
    corrected_p10 = []
    corrected_p90 = []
    for i in range(periods_hours):
        decay = EWMA_DECAY ** (i + 1)
        corr = ewma_offset * decay
        corrected_yhats.append(prophet_yhats[i] + corr)
        corrected_p10.append(prophet_p10[i] + corr)
        corrected_p90.append(prophet_p90[i] + corr)

    corrected_yhats = [max(0.0, y) for y in corrected_yhats]
    corrected_p10 = [max(0.0, y) for y in corrected_p10]
    corrected_p90 = [max(0.0, y) for y in corrected_p90]

    # Blend Prophet baseline with corrected
    blended_yhats = []
    blended_p10 = []
    blended_p90 = []
    for i in range(periods_hours):
        blended_yhats.append(
            (1 - seasonal_weight) * prophet_yhats[i]
            + seasonal_weight * corrected_yhats[i]
        )
        blended_p10.append(
            (1 - seasonal_weight) * prophet_p10[i] + seasonal_weight * corrected_p10[i]
        )
        blended_p90.append(
            (1 - seasonal_weight) * prophet_p90[i] + seasonal_weight * corrected_p90[i]
        )

    # Apply demand multiplier
    blended_yhats = [y * demand_multiplier for y in blended_yhats]
    blended_p10 = [y * demand_multiplier for y in blended_p10]
    blended_p90 = [y * demand_multiplier for y in blended_p90]

    # First-hour values for the response
    burn_rate_hourly = max(0.0, blended_yhats[0])
    burn_rate_per_min = burn_rate_hourly / 60.0

    # EWMA component (for transparency)
    ewma_component = ewma_offset * EWMA_DECAY / 60.0 * demand_multiplier

    # Seasonal component (from Prophet decomposition, approximated)
    seasonal_component = prophet_yhats[0] / 60.0 if len(prophet_yhats) > 0 else None

    # Confidence from PI width
    p10 = blended_p10[0]
    p50 = blended_yhats[0]
    p90 = blended_p90[0]
    conf_label = label_from_band(p10, p50, p90)
    confidence_enum = _confidence_from_cv(conf_label.pi_width_ratio)
    regime_enum = _regime_from_cv(conf_label.pi_width_ratio)

    # ETA
    eta_minutes = None
    eta_p10_minutes = None
    eta_p50_minutes = None
    eta_p90_minutes = None
    if burn_rate_per_min > 1e-6:
        eta_minutes = (current_balance - SAFETY_THRESHOLD) / burn_rate_per_min
        p10_rate = max(1e-6, p10 / 60.0)
        p50_rate = max(1e-6, p50 / 60.0)
        p90_rate = max(1e-6, p90 / 60.0)
        eta_p10_minutes = (current_balance - SAFETY_THRESHOLD) / p10_rate
        eta_p50_minutes = (current_balance - SAFETY_THRESHOLD) / p50_rate
        eta_p90_minutes = (current_balance - SAFETY_THRESHOLD) / p90_rate

    # Warning
    warning = None
    if conf_label.pi_width_ratio >= 0.80:
        warning = "Wide prediction interval — low confidence forecast"
    if fit.n_points < 336:
        warning = "Limited history (<14 days) — seasonal patterns may be unstable"

    return ForecastResponse(
        agent_id=agent_id,
        scope=ScopeEnum.PROVIDER,
        provider_id=ProviderEnum(provider_id),
        current_balance=max(0.0, current_balance),
        burn_rate_bdt_per_min=round(burn_rate_per_min, 4),
        ewma_component=round(ewma_component, 4),
        seasonal_component=round(seasonal_component, 4)
        if seasonal_component is not None
        else None,
        seasonal_weight=round(seasonal_weight, 4),
        regime=regime_enum,
        eta_minutes=round(eta_minutes, 1) if eta_minutes is not None else None,
        eta_p10_minutes=round(eta_p10_minutes, 1)
        if eta_p10_minutes is not None
        else None,
        eta_p50_minutes=round(eta_p50_minutes, 1)
        if eta_p50_minutes is not None
        else None,
        eta_p90_minutes=round(eta_p90_minutes, 1)
        if eta_p90_minutes is not None
        else None,
        confidence=confidence_enum,
        confidence_reason=f"PI width ratio {conf_label.pi_width_ratio:.3f}",
        coefficient_of_variation=round(conf_label.pi_width_ratio, 4),
        warning=warning,
        demand_multiplier=demand_multiplier,
        window_minutes=60,
        computed_at=now,
    )


def _cold_forecast(
    *,
    agent_id: str,
    provider_id: str,
    history: pd.DataFrame,
    current_balance: float,
    demand_multiplier: float,
    now: datetime,
) -> ForecastResponse:
    """Cold path: naive 24h-lag predictor."""
    naive_df = naive_predict(history, periods_hours=1)
    burn_rate_hourly = max(0.0, float(naive_df["yhat"].iloc[0])) * demand_multiplier
    burn_rate_per_min = burn_rate_hourly / 60.0

    # Confidence from naive bands
    p10 = float(naive_df["yhat_lower"].iloc[0]) * demand_multiplier
    p50 = burn_rate_hourly
    p90 = float(naive_df["yhat_upper"].iloc[0]) * demand_multiplier
    conf_label = label_from_band(p10, p50, p90)
    confidence_enum = _confidence_from_cv(conf_label.pi_width_ratio)
    regime_enum = _regime_from_cv(conf_label.pi_width_ratio)

    # ETA
    eta_minutes = naive_forecast_minutes_remaining(
        current_balance_bdt=current_balance,
        history=history,
        safety_threshold_bdt=SAFETY_THRESHOLD,
    )

    # EWMA component is 0 in cold path (no Prophet residuals)
    ewma_component = 0.0

    n_points = len(history)
    has_enough = n_points >= WARM_THRESHOLD
    is_pending = forecaster_state.is_pending(agent_id, provider_id)

    warning_parts = []
    if not has_enough:
        warning_parts.append(
            f"Cold start: {n_points} hourly points < {WARM_THRESHOLD} threshold"
        )
    else:
        warning_parts.append("Prophet model not yet cached — using naive baseline")

    if is_pending:
        warning_parts.append("Background Prophet fit in progress")

    return ForecastResponse(
        agent_id=agent_id,
        scope=ScopeEnum.PROVIDER,
        provider_id=ProviderEnum(provider_id),
        current_balance=max(0.0, current_balance),
        burn_rate_bdt_per_min=round(burn_rate_per_min, 4),
        ewma_component=round(ewma_component, 4),
        seasonal_component=None,
        seasonal_weight=0.0,
        regime=regime_enum,
        eta_minutes=round(eta_minutes, 1) if eta_minutes is not None else None,
        eta_p10_minutes=None,
        eta_p50_minutes=None,
        eta_p90_minutes=None,
        confidence=confidence_enum,
        confidence_reason=f"Cold start — {conf_label.pi_width_ratio:.3f}",
        coefficient_of_variation=round(conf_label.pi_width_ratio, 4),
        warning="; ".join(warning_parts),
        demand_multiplier=demand_multiplier,
        window_minutes=120,
        computed_at=now,
    )


def _empty_response(
    *,
    agent_id: str,
    provider_id: str,
    current_balance: float,
    demand_multiplier: float,
    now: datetime,
    warning: str,
) -> ForecastResponse:
    """Empty response for insufficient data."""
    return ForecastResponse(
        agent_id=agent_id,
        scope=ScopeEnum.PROVIDER,
        provider_id=ProviderEnum(provider_id),
        current_balance=max(0.0, current_balance),
        burn_rate_bdt_per_min=0.0,
        ewma_component=0.0,
        seasonal_component=None,
        seasonal_weight=0.0,
        regime=RegimeEnum.NORMAL,
        eta_minutes=None,
        eta_p10_minutes=None,
        eta_p50_minutes=None,
        eta_p90_minutes=None,
        confidence=ConfidenceEnum.LOW,
        confidence_reason="Insufficient data",
        coefficient_of_variation=None,
        warning=warning,
        demand_multiplier=demand_multiplier,
        window_minutes=0,
        computed_at=now,
    )
