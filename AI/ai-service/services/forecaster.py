"""Pure EWMA forecaster — no Prophet, no training, no model cache.

Predicts hourly cash-out drain using:
  1. EWMA on daily history → predicted daily total
  2. Profile expansion → 24 hourly values
  3. Confidence from EWMA residual variance
  4. ETA from predicted hourly rate vs. current balance

Usage:
    from services.forecaster import forecast

    result = forecast(
        conn,
        agent_id="AG-014",
        provider_id="bkash",
        current_balance=20000.0,
    )
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

from data_access.repository import load_daily_drain_history
from models.enums import ConfidenceEnum, ProviderEnum, RegimeEnum, ScopeEnum
from models.schemas import ForecastResponse
from services.confidence import label_from_band
from services.naive_baseline import (
    EWMA_ALPHA,
    ewma_cv_from_residuals,
    ewma_forecast_minutes_remaining,
    ewma_predict_daily,
    expand_daily_to_hourly,
)

logger = logging.getLogger(__name__)

# Safety threshold for ETA calculation (BDT)
SAFETY_THRESHOLD = 5_000.0

# Minimum daily points to produce a meaningful forecast
MIN_DAILY_POINTS = 3


def _parse_daily(raw: List[Dict]):
    """Convert repository dicts [{'ds': str, 'y': float}] → DataFrame."""
    import pandas as pd

    if not raw:
        return pd.DataFrame(columns=["ds", "y"])
    df = pd.DataFrame(raw)
    df["ds"] = pd.to_datetime(df["ds"])
    df["y"] = df["y"].astype(float)
    return df.sort_values("ds").reset_index(drop=True)


def _confidence_from_cv(cv: float) -> ConfidenceEnum:
    if cv < 0.15:
        return ConfidenceEnum.HIGH
    elif cv < 0.35:
        return ConfidenceEnum.MEDIUM
    else:
        return ConfidenceEnum.LOW


def _regime_from_cv(cv: float) -> RegimeEnum:
    if cv < 0.25:
        return RegimeEnum.NORMAL
    else:
        return RegimeEnum.VOLATILE


def _resolve_demand_mult(
    query_demand_mult: float,
    provider_id: str,
    demand_mult_provider: Optional[str] = None,
) -> float:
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
    """Generate an EWMA-based forecast for (agent, provider).

    Pipeline:
      1. Load daily drain history from DB
      2. EWMA predict next day's total
      3. Expand daily → hourly via MFS 24h profile
      4. Compute confidence, regime, ETA
      5. Fill ForecastResponse
    """
    resolved_mult = _resolve_demand_mult(demand_mult, provider_id, demand_mult_provider)
    now = datetime.now(timezone.utc)

    # Load daily history
    raw = load_daily_drain_history(conn, agent_id, provider_id, days=365)
    history = _parse_daily(raw)

    if len(history) < MIN_DAILY_POINTS:
        return _empty_response(
            agent_id=agent_id,
            provider_id=provider_id,
            current_balance=current_balance,
            demand_multiplier=resolved_mult,
            now=now,
            warning=(
                f"Insufficient history: {len(history)} daily points "
                f"< {MIN_DAILY_POINTS} minimum."
            ),
        )

    # ── Step 1: EWMA daily prediction ──────────────────────────────
    daily_pred = ewma_predict_daily(history, periods_days=1)
    daily_total = float(daily_pred["yhat"].iloc[0])
    daily_lower = float(daily_pred["yhat_lower"].iloc[0])
    daily_upper = float(daily_pred["yhat_upper"].iloc[0])

    # ── Step 2: Expand to hourly via profile ───────────────────────
    hourly = expand_daily_to_hourly(daily_total * resolved_mult)
    hourly_lower = expand_daily_to_hourly(daily_lower * resolved_mult)
    hourly_upper = expand_daily_to_hourly(daily_upper * resolved_mult)

    # First-hour values
    burn_rate_hourly = max(0.0, hourly[0])
    burn_rate_per_min = burn_rate_hourly / 60.0

    p10 = max(0.0, hourly_lower[0])
    p50 = burn_rate_hourly
    p90 = max(0.0, hourly_upper[0])

    # ── Step 3: Confidence & regime from EWMA CV ───────────────────
    cv = ewma_cv_from_residuals(history, alpha=EWMA_ALPHA)
    confidence_enum = _confidence_from_cv(cv)
    regime_enum = _regime_from_cv(cv)

    # Also use PI-width ratio for the confidence reason string
    conf_label = label_from_band(p10, p50, p90)

    # ── Step 4: ETA ────────────────────────────────────────────────
    eta_minutes = ewma_forecast_minutes_remaining(
        current_balance_bdt=current_balance,
        predicted_hourly_bdt=burn_rate_hourly,
        safety_threshold_bdt=SAFETY_THRESHOLD,
    )

    # Per-percentile ETAs
    eta_p10_minutes = None
    eta_p50_minutes = None
    eta_p90_minutes = None
    if p10 > 1e-6:
        eta_p10_minutes = max(0.0, (current_balance - SAFETY_THRESHOLD) / (p10 / 60.0))
    if p50 > 1e-6:
        eta_p50_minutes = max(0.0, (current_balance - SAFETY_THRESHOLD) / (p50 / 60.0))
    if p90 > 1e-6:
        eta_p90_minutes = max(0.0, (current_balance - SAFETY_THRESHOLD) / (p90 / 60.0))

    # ── Step 5: Warning ────────────────────────────────────────────
    warning = None
    if cv >= 0.35:
        warning = f"High volatility (CV={cv:.2f}) — forecast may be unreliable"
    elif len(history) < 14:
        warning = f"Limited history ({len(history)} days) — patterns may be unstable"

    # ── Step 6: EWMA component (for transparency) ──────────────────
    # The EWMA daily rate divided by 60 gives per-minute, but the
    # ewma_component field is the EWMA's contribution to hourly rate.
    ewma_component = burn_rate_hourly

    return ForecastResponse(
        agent_id=agent_id,
        scope=ScopeEnum.PROVIDER,
        provider_id=ProviderEnum(provider_id),
        current_balance=max(0.0, current_balance),
        burn_rate_bdt_per_min=round(burn_rate_per_min, 4),
        ewma_component=round(ewma_component, 4),
        seasonal_component=None,  # no seasonal model in pure EWMA
        seasonal_weight=0.0,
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
        confidence_reason=f"EWMA CV={cv:.3f}, PI width ratio={conf_label.pi_width_ratio:.3f}",
        coefficient_of_variation=round(cv, 4),
        warning=warning,
        demand_multiplier=resolved_mult,
        window_minutes=1440,  # 24h — EWMA uses daily window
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
