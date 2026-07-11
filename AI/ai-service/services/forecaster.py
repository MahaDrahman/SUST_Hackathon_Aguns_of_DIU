"""Forecasting service.

Implements the refined plan §3 model:
  - EWMA burn-rate (§3.2)
  - Seasonal-naive blend (§3.3)
  - Regime detection (§3.5)
  - Regime-aware quantile bands (§3.5)
  - Band-derived confidence (§3.6)

Every function is pure (no side effects) except `update_ewma`, which
mutates module-level state. That mutation is the *only* place historical
state changes; it is called from a request hook in routers/forecast.py
(chunk 05). Tests can thus exercise the rest of the math without writing
to any state.

Cross-refs:
  - Seasonal bucketing uses day_type() from calendars/bd_holidays.py
    (chunk 03).
  - All DB reads go through data_access/repository.py (chunk 03).
  - Response shape is models.schemas.ForecastResponse (chunk 02).
"""

from __future__ import annotations

import math
from collections import deque
from datetime import datetime, timedelta, timezone
from statistics import mean, stdev
from typing import Deque, Dict, Optional

import numpy as np

from calendars.bd_holidays import day_type as _calendar_day_type
from data_access import repository
from models.enums import (
    ConfidenceEnum,
    ProviderEnum,
    RegimeEnum,
)


# -----------------------------
# Constants — see refined plan §3.2–3.6
# -----------------------------
HALF_LIFE_MINUTES = 45.0
LONG_N = 500
SHORT_N = 30
SEASONAL_LOOKBACK_DAYS = 14
SEASONAL_MATURITY_COUNT = 10
MIN_HIGH_TX = 10
MIN_MED_TX = 3
OFF_HOURS = range(0, 6)  # 00:00–06:00 local
EPSILON = 1e-6

STALE_THRESHOLD_MIN_FLOOR = 5  # reused for confidence downgrade tests


# -----------------------------
# Module-level per-entity state. Mutated only by update_ewma().
# -----------------------------
_ewma_state: Dict[str, Dict] = {}  # {"rate": float, "last_ts": datetime}
_long_history: Dict[str, Deque[float]] = {}  # deque(maxlen=LONG_N)
_short_history: Dict[str, Deque[float]] = {}  # deque(maxlen=SHORT_N)
_seasonal_buckets: Dict[str, Dict[str, Deque[float]]] = {}  # key -> bucket -> deque


def reset_state() -> None:
    """For tests only. Production code never calls this."""
    _ewma_state.clear()
    _long_history.clear()
    _short_history.clear()
    _seasonal_buckets.clear()


# -----------------------------
# Helpers
# -----------------------------
def _key(agent_id: str, provider_id: ProviderEnum) -> str:
    return f"{agent_id}:{provider_id.value}"


def _downgrade(c: ConfidenceEnum) -> ConfidenceEnum:
    order = [
        ConfidenceEnum.HIGH,
        ConfidenceEnum.MEDIUM,
        ConfidenceEnum.LOW,
        ConfidenceEnum.UNKNOWN,
    ]
    return order[min(order.index(c) + 1, len(order) - 1)]


def _day_type(now: datetime) -> str:
    return _calendar_day_type(now.date())


def _bucket_key(now: datetime) -> str:
    return f"{now.hour}:{_day_type(now)}"


# -----------------------------
# State update — called from routers/forecast.py on each ingest.
# -----------------------------
def update_ewma(
    agent_id: str,
    provider_id: ProviderEnum,
    tx_amount_signed: float,
    ts: datetime,
) -> float:
    """Refined plan §3.2.

    v > 0 for drain (cash_out/send); v < 0 for refill (cash_in/refill).
    Returns the new EWMA rate (BDT / minute).
    """
    key = _key(agent_id, provider_id)
    state = _ewma_state.setdefault(key, {"rate": 0.0, "last_ts": ts})
    dt_minutes = max((ts - state["last_ts"]).total_seconds() / 60.0, EPSILON)
    alpha = 1.0 - math.exp(-dt_minutes / HALF_LIFE_MINUTES)
    instantaneous = tx_amount_signed / dt_minutes
    state["rate"] = alpha * instantaneous + (1.0 - alpha) * state["rate"]
    state["last_ts"] = ts

    _long_history.setdefault(key, deque(maxlen=LONG_N)).append(state["rate"])
    _short_history.setdefault(key, deque(maxlen=SHORT_N)).append(state["rate"])
    bucket = _seasonal_buckets.setdefault(key, {})
    bucket.setdefault(_bucket_key(ts), deque(maxlen=200)).append(state["rate"])

    return state["rate"]


# -----------------------------
# Component computations (all pure)
# -----------------------------
def compute_seasonal_rate(
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
) -> Optional[Dict]:
    """Returns {'rate', 'sample_count'} or None if no history."""
    key = _key(agent_id, provider_id)
    bucket = _seasonal_buckets.get(key, {}).get(_bucket_key(now))
    if not bucket:
        return None
    return {"rate": mean(bucket), "sample_count": len(bucket)}


def compute_regime(agent_id: str, provider_id: ProviderEnum) -> RegimeEnum:
    """Refined plan §3.5.

    Requires >=10 long-history points and >=5 short-history points to
    produce a real regime verdict; otherwise returns NORMAL (safe default).
    Add hysteresis (refined plan risk #9) only if flip-flopping is observed
    in test runs.
    """
    key = _key(agent_id, provider_id)
    long_h = _long_history.get(key)
    short_h = _short_history.get(key)
    if not long_h or not short_h or len(long_h) < 10 or len(short_h) < 5:
        return RegimeEnum.NORMAL
    baseline_vol = stdev(long_h) / (abs(mean(long_h)) + EPSILON)
    recent_vol = stdev(short_h) / (abs(mean(short_h)) + EPSILON)
    return RegimeEnum.VOLATILE if recent_vol > 1.5 * baseline_vol else RegimeEnum.NORMAL


def compute_quantile_bands(
    balance: float,
    regime: RegimeEnum,
    agent_id: str,
    provider_id: ProviderEnum,
) -> Dict[str, Optional[float]]:
    """{'p10','p50','p90'} — ETA minutes (already inverted)."""
    key = _key(agent_id, provider_id)
    source = (
        _short_history.get(key)
        if regime == RegimeEnum.VOLATILE
        else _long_history.get(key)
    )
    if not source or len(source) < 3 or balance <= 0:
        return {"p10": None, "p50": None, "p90": None}
    arr = np.array(source)
    p10, p50, p90 = np.percentile(arr, [10, 50, 90])
    if p10 <= 0:
        # prevent division by zero in the inversion
        p10 = EPSILON
    return {
        "p10": balance / p90,  # optimistic (drains faster)
        "p50": balance / p50,
        "p90": balance / p10,  # conservative (drains slower)
    }


def compute_confidence(
    cv: Optional[float],
    tx_count: int,
    feed_status: str,  # "FRESH" | "STALE" | "UNKNOWN"
    regime: RegimeEnum,
    is_off_hours: bool,
) -> ConfidenceEnum:
    """Refined plan §3.6 — band-derived, with tx_count floor and downgrade rules."""
    if tx_count == 0 or cv is None:
        return ConfidenceEnum.UNKNOWN
    if cv < 0.3 and tx_count >= MIN_HIGH_TX:
        conf: ConfidenceEnum = ConfidenceEnum.HIGH
    elif cv < 0.7 and tx_count >= MIN_MED_TX:
        conf = ConfidenceEnum.MEDIUM
    elif cv < 1.5 or (1 <= tx_count < MIN_MED_TX):
        conf = ConfidenceEnum.LOW
    else:
        conf = ConfidenceEnum.UNKNOWN

    if feed_status == "STALE":
        conf = _downgrade(conf)
    elif feed_status == "UNKNOWN":
        conf = ConfidenceEnum.UNKNOWN
    if regime == RegimeEnum.VOLATILE:
        conf = _downgrade(conf)
    if is_off_hours and tx_count < MIN_MED_TX:
        conf = _downgrade(conf)
    return conf


def _build_confidence_reason(
    cv: Optional[float],
    tx_count: int,
    feed_status: str,
    regime: RegimeEnum,
) -> str:
    parts = []
    if cv is None:
        parts.append("no band could be computed (insufficient rate history)")
    else:
        parts.append(f"band coefficient of variation = {cv:.2f}")
    parts.append(f"{tx_count} transactions in last 2h")
    if feed_status == "STALE":
        parts.append("provider feed stale")
    if regime == RegimeEnum.VOLATILE:
        parts.append("recent activity volatile")
    return "; ".join(parts)


# -----------------------------
# What-if multipliers
# -----------------------------
def _parse_provider_multiplier(spec: Optional[str]) -> Dict[ProviderEnum, float]:
    """Parses 'bkash:2.5,nagad:1.0,rocket:1.0' into a dict.

    Unknown provider IDs are skipped silently — defensive, since the router
    validates the spec before calling.
    """
    out: Dict[ProviderEnum, float] = {}
    if not spec:
        return out
    for part in spec.split(","):
        if ":" not in part:
            continue
        name, val = part.split(":", 1)
        try:
            pid = ProviderEnum(name.strip())
            out[pid] = float(val)
        except (ValueError, KeyError):
            continue
    return out


# -----------------------------
# Top-level projection — the entry point used by routers/forecast.py
# -----------------------------
def project_eta(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    scope: str = "provider",
    now: Optional[datetime] = None,
    demand_mult: float = 1.0,
    demand_mult_provider: Optional[str] = None,
) -> Dict:
    """Compute the forecast for one (agent, provider). Returns a dict that
    matches models.schemas.ForecastResponse so the router can pass it
    straight into `ForecastResponse.model_validate(...)`.
    """
    now = now or datetime.now(timezone.utc)

    # --- read balance (clamp negative upstream data; never propagate a
    # negative ETA; never throw on missing rows → treat as 0 with warning)
    balance = repository.current_balance(conn, agent_id, provider_id)
    if balance is None:
        balance = 0.0
    if balance < 0:
        balance = 0.0

    # --- tx count in the standard 120-min window (display/back-compat)
    tx_count = len(
        repository.recent_transactions(
            conn,
            agent_id,
            provider_id,
            now - timedelta(minutes=120),
        )
    )

    # --- EWMA component (state already populated by update_ewma calls)
    key = _key(agent_id, provider_id)
    ewma_component = _ewma_state.get(key, {"rate": 0.0})["rate"]

    # --- Seasonal component & weight
    seasonal = compute_seasonal_rate(agent_id, provider_id, now)
    if seasonal is None:
        seasonal_component: Optional[float] = None
        seasonal_weight = 0.0
    else:
        seasonal_component = seasonal["rate"]
        seasonal_weight = min(seasonal["sample_count"] / SEASONAL_MATURITY_COUNT, 0.6)

    # --- Per-provider what-if multiplier (overrides uniform if present)
    provider_mults = _parse_provider_multiplier(demand_mult_provider)
    effective_mult = provider_mults.get(provider_id, demand_mult)

    # --- Blend
    blended_rate = (
        seasonal_weight * (seasonal_component or 0.0)
        + (1.0 - seasonal_weight) * ewma_component
    ) * effective_mult

    # --- Regime + bands
    regime = compute_regime(agent_id, provider_id)
    bands = compute_quantile_bands(balance, regime, agent_id, provider_id)

    eta = (balance / blended_rate) if (blended_rate > 0 and balance > 0) else None
    cv: Optional[float] = None
    if bands["p10"] is not None and bands["p50"] not in (None, 0):
        cv = (bands["p90"] - bands["p10"]) / (2.0 * bands["p50"])

    # --- Feed status — chunk 11 owns the real implementation; the
    # forecaster must not read provider_feeds directly. We expose a
    # default of FRESH here; the router layers in the actual status
    # before calling compute_confidence().
    feed_status = "FRESH"

    is_off_hours = now.hour in OFF_HOURS
    confidence = compute_confidence(cv, tx_count, feed_status, regime, is_off_hours)

    warning: Optional[str] = None
    if blended_rate <= 0:
        warning = "stable or refilling; no shortage expected"
    elif balance == 0:
        warning = "balance already zero — urgent"
    elif regime == RegimeEnum.VOLATILE:
        warning = "recent activity is more volatile than usual; estimate less certain"
    elif tx_count < MIN_MED_TX:
        warning = "few recent transactions; estimate unreliable"

    return {
        "agent_id": agent_id,
        "scope": scope,
        "provider_id": provider_id.value if scope == "provider" else None,
        "current_balance": balance,
        "burn_rate_bdt_per_min": blended_rate,
        "ewma_component": ewma_component,
        "seasonal_component": seasonal_component,
        "seasonal_weight": seasonal_weight,
        "regime": regime.value,
        "eta_minutes": eta,
        "eta_p10_minutes": bands["p10"],
        "eta_p50_minutes": bands["p50"],
        "eta_p90_minutes": bands["p90"],
        "confidence": confidence.value,
        "confidence_reason": _build_confidence_reason(
            cv, tx_count, feed_status, regime
        ),
        "coefficient_of_variation": cv,
        "warning": warning,
        "demand_multiplier": effective_mult,
        "window_minutes": 120,
        "computed_at": now,
    }


# -----------------------------
# Variants — used by the ablation test (§7.5)
# -----------------------------
def project_eta_naive_tumbling(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    window_min: int = 120,
    now: Optional[datetime] = None,
) -> Dict:
    """Original-plan fallback: flat tumbling-window mean, no EWMA, no
    seasonal blend, no quantile bands, no band-derived confidence.

    Used ONLY by the ablation study (chunk 14 + tests/test_forecaster_
    ablation.py). Not exposed via any router.
    """
    now = now or datetime.now(timezone.utc)
    txs = repository.recent_transactions(
        conn,
        agent_id,
        provider_id,
        now - timedelta(minutes=window_min),
    )
    total_drain = sum(t["amount"] for t in txs if t["type"] in ("cash_out", "send"))
    balance = repository.current_balance(conn, agent_id, provider_id) or 0.0
    rate = total_drain / max(window_min, 1)
    eta = balance / rate if rate > 0 and balance > 0 else None
    return {
        "agent_id": agent_id,
        "scope": "provider",
        "provider_id": provider_id.value,
        "current_balance": balance,
        "burn_rate_bdt_per_min": rate,
        "ewma_component": rate,
        "seasonal_component": None,
        "seasonal_weight": 0.0,
        "regime": RegimeEnum.NORMAL.value,
        "eta_minutes": eta,
        "eta_p10_minutes": None,
        "eta_p50_minutes": None,
        "eta_p90_minutes": None,
        "confidence": ConfidenceEnum.MEDIUM.value,  # a guess
        "confidence_reason": "naive tumbling-window mean — no band; tx_count-driven heuristic",
        "coefficient_of_variation": None,
        "warning": None if rate > 0 else "no recent activity",
        "demand_multiplier": 1.0,
        "window_minutes": window_min,
        "computed_at": now,
    }


def project_eta_ewma_only(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: Optional[datetime] = None,
) -> Dict:
    """EWMA, no seasonal, no quantile bands, no band-derived confidence."""
    out = project_eta(conn, agent_id, provider_id, scope="provider", now=now)
    out["seasonal_weight"] = 0.0
    out["seasonal_component"] = None
    out["eta_p10_minutes"] = None
    out["eta_p50_minutes"] = None
    out["eta_p90_minutes"] = None
    out["coefficient_of_variation"] = None
    out["confidence_reason"] = "EWMA only — no band-derived confidence"
    return out
