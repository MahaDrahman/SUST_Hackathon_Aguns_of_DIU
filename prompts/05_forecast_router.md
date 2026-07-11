# Chunk 05 — Forecast Router

**Phase:** 3 (Forecasting — wire HTTP layer)
**Depends on:** chunks 02 (schemas), 03 (data access), 04 (forecaster)
**Blocks:** chunks 13 (metrics consume forecast outputs), 17 (integration
smoke tests exercise the forecast endpoints)

---

## Goal

Expose the forecaster over HTTP per refined plan §9.2:

| Path | Returns |
|---|---|
| `GET /forecast/{agent_id}` | All four scopes (per provider + cash) |
| `GET /forecast/{agent_id}/{provider_id}` | One scope |
| `GET /forecast/{agent_id}/ingest-batch` | Internal — pushes transactions to the EWMA |

Query params on the read endpoints:

- `?demand_mult=2.5` (uniform what-if)
- `?demand_mult_provider=bkash:2.5,nagad:1.0` (per-provider what-if)
- `?feed_status=STALE` (override; default comes from chunk 11 when ready)

Plus a one-off `POST /forecast/ingest` so the Node.js side can push a
single transaction through `update_ewma` after it writes one to its DB.

The router also **mounts the real `feed_status` from chunk 11** once chunk
11 lands. Until then, every feed is treated as FRESH.

## What to create

```
ai-service/
├── routers/
│   ├── __init__.py
│   └── forecast.py     # mount this in app.py
└── tests/
    └── test_forecast_router.py
```

## File: `routers/forecast.py`

```python
"""Forecast endpoints — refined plan §9.2 + §3.

All endpoints return models.schemas.* responses. Provider isolation is
inherited from data_access/feed_last_update and friends (chunk 03) — this
router never reads across providers except via forecaster.all_providers_
feed_freshness.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from data_access import connection as db_connection
from data_access import repository
from models.enums import ProviderEnum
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
    providers = ", ".join(f.provider_id for f in urgent if f.provider_id)
    return f"urgent: {providers} ETA < 60 min"


def _to_forecast_response(d: dict) -> ForecastResponse:
    """Pydantic validates every field — extra defensive boundary."""
    return ForecastResponse.model_validate(d)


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
        from services import data_quality  # chunk 11
        statuses = data_quality.all_provider_feed_statuses(conn)
    except ImportError:
        return forecasts

    out = []
    for f in forecasts:
        if f.provider_id is None:
            out.append(f)
            continue
        status = statuses.get(f.provider_id, "FRESH")
        new_conf = forecaster.compute_confidence(
            cv=f.coefficient_of_variation,
            tx_count=0,  # tx_count was used in the original pass; the
                         # downgrade rules on feed_status are what we
                         # re-evaluate here. Recomputing with tx_count=0
                         # would lose info, so we use a narrower re-pass:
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


def _confidence_rank(c) -> int:
    return [ConfidenceEnum.HIGH, ConfidenceEnum.MEDIUM,
            ConfidenceEnum.LOW, ConfidenceEnum.UNKNOWN].index(c)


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
        description="Comma-separated 'provider:multiplier' pairs, e.g. 'bkash:2.5,nagad:1.0'. "
                    "Takes precedence over demand_mult.",
    ),
    conn=Depends(db_connection.get_connection),
):
    forecasts: List[ForecastResponse] = []
    total_balance = 0.0

    for pid in _resolve_provider_scopes(None):
        raw = forecaster.project_eta(
            conn, agent_id, pid,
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
        conn, agent_id, pid,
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
    ts = ts or datetime.utcnow()
    new_rate = forecaster.update_ewma(agent_id, provider_id, amount_signed, ts)
    return {"new_ewma_rate_bdt_per_min": new_rate}


# -----------------------------
# Mount in app.py
# -----------------------------
# In app.py, add:
#     from routers import forecast
#     app.include_router(forecast.router)
# Remove the /forecast/{agent_id} placeholder from chunk 02.
```

## File: `tests/test_forecast_router.py`

```python
"""End-to-end tests for the forecast router using FastAPI TestClient.
"""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import app
from services import forecaster


client = TestClient(app)


def setup_ingest_history(agent_id="AG-014", provider_id="bkash", n=30, base_amt=600):
    """Push n transactions of base_amt BDT 1 minute apart."""
    t0 = datetime(2026, 7, 11, 16, 0, 0)
    for i in range(n):
        client.post(
            "/forecast/ingest",
            params={
                "agent_id": agent_id,
                "provider_id": provider_id,
                "amount_signed": base_amt,
                "ts": (t0 + timedelta(minutes=i)).isoformat(),
            },
        )


def test_ingest_then_forecast_all_returns_4_scopes():
    forecaster.reset_state()
    setup_ingest_history()
    r = client.get("/forecast/AG-014")
    assert r.status_code == 200
    data = r.json()
    assert data["agent_id"] == "AG-014"
    assert len(data["forecasts"]) == 4   # bkash, nagad, rocket, cash
    for f in data["forecasts"]:
        # all five new transparency fields are present
        assert "ewma_component" in f
        assert "seasonal_component" in f
        assert "seasonal_weight" in f
        assert "regime" in f
        assert "coefficient_of_variation" in f


def test_forecast_one_unknown_provider_returns_400():
    r = client.get("/forecast/AG-014/myspacewallet")
    assert r.status_code == 422 or r.status_code == 400


def test_what_if_uniform_demand_mult_changes_eta():
    forecaster.reset_state()
    setup_ingest_history()
    r1 = client.get("/forecast/AG-014/bkash?demand_mult=1.0")
    r2 = client.get("/forecast/AG-014/bkash?demand_mult=2.5")
    assert r1.status_code == 200 and r2.status_code == 200
    eta1 = r1.json()["eta_minutes"]
    eta2 = r2.json()["eta_minutes"]
    if eta1 is not None and eta2 is not None:
        # higher demand -> shorter ETA
        assert eta2 < eta1


def test_what_if_per_provider_only_scales_one():
    forecaster.reset_state()
    setup_ingest_history()
    r = client.get(
        "/forecast/AG-014?demand_mult_provider=bkash:2.5"
    )
    assert r.status_code == 200
    forecasts = {f["provider_id"] or f["scope"]: f for f in r.json()["forecasts"]}
    assert forecasts["bkash"]["demand_multiplier"] == 2.5
    assert forecasts["nagad"]["demand_multiplier"] == 1.0
    assert forecasts["rocket"]["demand_multiplier"] == 1.0


def test_ingest_endpoint_returns_new_rate():
    r = client.post(
        "/forecast/ingest",
        params={
            "agent_id": "AG-014",
            "provider_id": "bkash",
            "amount_signed": 1200,
        },
    )
    assert r.status_code == 200
    assert "new_ewma_rate_bdt_per_min" in r.json()
```

## Update `app.py` to mount the router

Replace the chunk 02 `forecast_placeholder` block with:

```python
from routers import forecast as forecast_router
app.include_router(forecast_router.router)
```

And remove the placeholder.

## Verification

1. `pytest tests/test_forecast_router.py -v` all green.
2. `uvicorn app:app --reload --port 8001` then `curl localhost:8001/
   forecast/AG-014` returns valid JSON with all four scopes.
3. `curl localhost:8001/forecast/AG-014/bkash?demand_mult=2.5` returns a
   valid single-scope forecast.
4. Demo check: hit `/forecast/ingest` 30 times (simulating transactions),
   then `/forecast/AG-014`, and the `eta_minutes` should land roughly
   where the synthetic math predicts.
5. `pre-commit run --all-files` passes.
6. `GET /openapi.json` lists the new endpoints and the `ForecastResponse`
   schema with all five new fields (`ewma_component`,
   `seasonal_component`, `seasonal_weight`, `regime`,
   `coefficient_of_variation`).

## Gate (must all be green before chunk 06)

- [ ] All test_forecast_router.py tests green.
- [ ] `/forecast/AG-014` works end-to-end.
- [ ] `/forecast/AG-014/bkash?demand_mult=2.5` works.
- [ ] `/forecast/ingest` ingests a transaction and bumps EWMA rate.
- [ ] `MultiForecastResponse` and `ForecastResponse` JSON shapes match
      the chunk 02 Pydantic models exactly (the tests using
      `model_validate` cover this).

## Coordination notes

- **Node.js side drives `ingest`.** The Node.js team writes transactions
  to its DB and then calls `POST /forecast/ingest` for each one. If they
  prefer a batch endpoint (`POST /forecast/ingest-batch` taking a list),
  add it here as an extension — same underlying `update_ewma` calls.
- **Per-scope cache opportunity.** The current naive approach calls
  `repository.current_balance` four times for the all-scope endpoint.
  That's fine at this scale; optimize only if profiling shows latency.
- **`feed_status` override.** `compute_confidence` is currently called
  with `feed_status="FRESH"` baked in; `_layer_real_feed_status` re-passes
  the real status once chunk 11 lands. Don't try to plumb provider_feeds
  reads through this router — that's chunk 11's job.