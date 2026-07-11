# Chunk 10 — Anomaly Router

**Phase:** 4 (Anomaly detection — wire HTTP layer)
**Depends on:** chunks 02 (schemas), 03 (data access), 06+07+08 (all five
detectors), 09 (`combine_anomalies`)
**Blocks:** chunks 13 (metrics call this), 17 (integration smoke tests
exercise scenarios B)

---

## Goal

Expose the anomaly detection over HTTP per refined plan §9.2:

- `GET /anomalies/{agent_id}` → all detectors, all 4 scopes, combined
- `GET /anomalies/{agent_id}/{provider_id}` → single scope
- `POST /anomalies/batch` → many agents at once (Ops View page load)

This chunk is also where the **schema-level safety invariants** get
bolted onto detector outputs:

- `advisory_only: True` (always)
- `anomaly_id` (uuid-style)
- `detected_at = now`

…AND where the **ensemble combiner** (chunk 09) is invoked before
returning.

## What to create

```
routers/
├── __init__.py
└── anomalies.py      ← this chunk
└── tests/
    └── test_anomaly_router.py
```

## File: `routers/anomalies.py`

```python
"""Anomaly endpoints — refined plan §9.2 + §4.

Single agent endpoint runs all 5 detectors across all 4 scopes
(bkash, nagad, rocket, cash), runs combine_anomalies, and returns the
result with all the schema-level invariants bolted on.

The router is the ONE place that adds:
  - advisory_only = True
  - anomaly_id (per anomaly, deterministic from type + provider + index)
  - detected_at = now
The detectors themselves return data only.

"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from data_access import connection as db_connection
from data_access import repository
from models.enums import AnomalyTypeEnum, ProviderEnum
from models.schemas import (
    Anomaly,
    AnomalyEvidence,
    AnomalyListResponse,
    AnomalyBatchResponse,
)
from services import anomaly as anomaly_service


router = APIRouter(prefix="/anomalies", tags=["anomalies"])


def _get_provider_or_400(provider: str) -> ProviderEnum:
    try:
        return ProviderEnum(provider.lower())
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown provider '{provider}'. Valid: "
                   f"{[p.value for p in ProviderEnum]}",
        )


def _resolve_scopes(specified: Optional[ProviderEnum]) -> List[ProviderEnum]:
    if specified is None:
        return list(ProviderEnum)
    return [specified]


def _wrap_anomaly(
    raw: Dict, agent_id: str, provider_id: ProviderEnum, idx: int,
    now: datetime,
) -> Dict:
    """Add the schema-level invariants detectors don't carry:
    anomaly_id, agent_id, provider_id, detected_at, advisory_only=true.

    Returned dict is valid input to Anomaly.model_validate.
    """
    out = dict(raw)
    out["anomaly_id"] = out.get("anomaly_id") or f"ANM-{now.strftime('%Y%m%d')}-{idx:03d}"
    out["agent_id"] = agent_id
    out["provider_id"] = provider_id
    out["advisory_only"] = True
    out["detected_at"] = now
    return out


def _run_all_detectors(
    conn, agent_id: str, provider_id: ProviderEnum, now: datetime,
) -> List[Dict]:
    """Run all five detectors + combiner for one (agent, provider)."""
    raw_results: List[Dict] = []
    raw_results.extend(
        anomaly_service.detect_velocity(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_repeated_amounts(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_balance_conflict(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_structuring(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_failure_rate(conn, agent_id, provider_id, now)
    )
    return raw_results


# -----------------------------
# Endpoints
# -----------------------------
@router.get(
    "/{agent_id}",
    response_model=AnomalyListResponse,
    summary="All five detectors across all four provider scopes for one agent.",
)
def anomalies_for_agent(
    agent_id: str,
    conn=Depends(db_connection.get_connection),
):
    now = datetime.utcnow()
    all_raw: List[Dict] = []
    idx = 0
    for pid in ProviderEnum:
        for raw in _run_all_detectors(conn, agent_id, pid, now):
            wrapped = _wrap_anomaly(raw, agent_id, pid, idx, now)
            all_raw.append(wrapped)
            idx += 1
    combined = anomaly_service.combine_anomalies(all_raw, now=now)
    anomalies = [Anomaly.model_validate(a) for a in combined]
    return AnomalyListResponse(agent_id=agent_id, anomalies=anomalies)


@router.get(
    "/{agent_id}/{provider_id}",
    response_model=AnomalyListResponse,
    summary="All five detectors restricted to one provider scope.",
)
def anomalies_for_agent_provider(
    agent_id: str,
    provider_id: str,
    conn=Depends(db_connection.get_connection),
):
    pid = _get_provider_or_400(provider_id)
    now = datetime.utcnow()
    all_raw = [
        _wrap_anomaly(raw, agent_id, pid, idx, now)
        for idx, raw in enumerate(_run_all_detectors(conn, agent_id, pid, now))
    ]
    combined = anomaly_service.combine_anomalies(all_raw, now=now)
    anomalies = [Anomaly.model_validate(a) for a in combined]
    return AnomalyListResponse(agent_id=agent_id, anomalies=anomalies)


@router.post(
    "/batch",
    response_model=AnomalyBatchResponse,
    summary="Run anomaly detection for many agents at once.",
)
def anomalies_batch(
    request_body: dict,    # {"agent_ids": ["AG-014", "AG-022"]}
    conn=Depends(db_connection.get_connection),
):
    agent_ids: List[str] = request_body.get("agent_ids", [])
    if not agent_ids:
        raise HTTPException(status_code=400, detail="agent_ids is required")
    if len(agent_ids) > 200:
        raise HTTPException(
            status_code=400,
            detail="batch size > 200; paginate or constrain",
        )

    now = datetime.utcnow()
    results: Dict[str, AnomalyListResponse] = {}
    for aid in agent_ids:
        all_raw = []
        idx = 0
        for pid in ProviderEnum:
            for raw in _run_all_detectors(conn, aid, pid, now):
                wrapped = _wrap_anomaly(raw, aid, pid, idx, now)
                all_raw.append(wrapped)
                idx += 1
        combined = anomaly_service.combine_anomalies(all_raw, now=now)
        anomalies = [Anomaly.model_validate(a) for a in combined]
        results[aid] = AnomalyListResponse(agent_id=aid, anomalies=anomalies)

    return AnomalyBatchResponse(results=results)
```

## Mount in `app.py`

```python
from routers import forecast as forecast_router
from routers import anomalies as anomalies_router

app.include_router(forecast_router.router)
app.include_router(anomalies_router.router)
```

## File: `tests/test_anomaly_router.py`

```python
"""End-to-end tests for the anomaly router."""
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from app import app
from services import anomaly as anomaly_service


client = TestClient(app)


def _seed_many_tx(seeded_db, n_baseline, n_burst, status="success"):
    """Lay down `n_baseline` quiet txs and `n_burst` burst txs on bkash
    AG-014 over the trailing week."""
    base = datetime(2026, 7, 4, 16, 0, 0)
    for d in range(7):
        for m in range(n_baseline // 7):
            seeded_db.execute(
                "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"T-base-{d}-{m}", "AG-014", "bkash",
                 (base + timedelta(days=d, minutes=m)).isoformat(sep=" "),
                 "cash_out", 200.0, f"H-{d}-{m}", status),
            )
    burst_t = datetime(2026, 7, 11, 16, 5, 0)
    for i in range(n_burst):
        seeded_db.execute(
            "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (f"T-burst-{i}", "AG-014", "bkash",
             (burst_t - timedelta(minutes=5) + timedelta(seconds=i * 5)).isoformat(sep=" "),
             "cash_out", 5000.0, f"H-burst-{i}", status),
        )


def test_anomalies_for_agent_returns_typed_response(seeded_db):
    _seed_many_tx(seeded_db, n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014")
    assert r.status_code == 200
    data = r.json()
    assert data["agent_id"] == "AG-014"
    for a in data["anomalies"]:
        assert a["advisory_only"] is True
        assert a["agent_id"] == "AG-014"
        assert a["anomaly_id"].startswith("ANM-")
        # All five detectors may emit; verify type is in the union.
        assert a["type"] in {
            "VELOCITY_SPIKE", "REPEATED_AMOUNT", "BALANCE_CONFLICT",
            "STRUCTURING_PATTERN", "ABNORMAL_FAILURE_RATE",
        }


def test_anomalies_single_provider_scope(seeded_db):
    _seed_many_tx(seeded_db, n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014/bkash")
    assert r.status_code == 200
    for a in r.json()["anomalies"]:
        assert a["provider_id"] == "bkash"


def test_unknown_provider_returns_400():
    r = client.get("/anomalies/AG-014/myspacewallet")
    assert r.status_code in (400, 422)


def test_anomalies_batch_returns_dict_keyed_by_agent():
    body = {"agent_ids": ["AG-014", "AG-999"]}
    r = client.post("/anomalies/batch", json=body)
    assert r.status_code == 200
    data = r.json()
    assert "AG-014" in data["results"]
    assert "AG-999" in data["results"]


def test_anomalies_batch_empty_list_is_400():
    r = client.post("/anomalies/batch", json={"agent_ids": []})
    assert r.status_code == 400


def test_composite_signal_present_when_2plus_distinct_fire(seeded_db):
    """Hard scenario: velocity spike + repeated amounts together ->
    both anomalies carry composite_signal."""
    _seed_many_tx(seeded_db, n_baseline=70, n_burst=8)
    r = client.get("/anomalies/AG-014/bkash")
    data = r.json()
    distinct_types_fired = {a["type"] for a in data["anomalies"]}
    if {"VELOCITY_SPIKE", "REPEATED_AMOUNT"}.issubset(distinct_types_fired):
        for a in data["anomalies"]:
            assert a.get("composite_signal") is not None
            assert "VELOCITY_SPIKE" in a["composite_signal"]["co_occurring_types"]
            assert "REPEATED_AMOUNT" in a["composite_signal"]["co_occurring_types"]


def test_response_includes_all_5_type_keys_in_openapi():
    """Even before all detectors fire, OpenAPI advertises the union."""
    r = client.get("/openapi.json")
    schema = r.json()
    # model 'Anomaly' should list all five type values
    anomaly_def = schema["components"]["schemas"]["Anomaly"]
    type_enum = anomaly_def["properties"]["type"]["enum"]
    assert set(type_enum) == {
        "VELOCITY_SPIKE", "REPEATED_AMOUNT", "BALANCE_CONFLICT",
        "STRUCTURING_PATTERN", "ABNORMAL_FAILURE_RATE",
    }
```

## Verification

1. `pytest tests/test_anomaly_router.py -v` — all green.
2. `uvicorn app:app --reload --port 8001`, then
   `curl localhost:8001/anomalies/AG-014` returns valid JSON.
3. `GET /openapi.json` lists all five `AnomalyTypeEnum` values under the
   `Anomaly.type` enum. (Test 7 above asserts this.)
4. `pre-commit run --all-files` passes.

## Gate (must all be green before chunk 11)

- [ ] All tests above pass.
- [ ] Manual smoke: with a known multi-detector scenario in the DB,
      `GET /anomalies/AG-014` returns at least one anomaly with a
      `composite_signal` block listing ≥2 distinct types.
- [ ] `recommendation` values are all valid Enum members (try fuzzing
      with `model_validate` on every returned anomaly).

## Coordination notes

- **Pydantic validation is the safety net.** Each anomaly dict goes
  through `Anomaly.model_validate(...)`; if any detector returns a value
  outside the schema (e.g., `score > 1.0`, free-string recommendation),
  FastAPI returns a 500. That 500 is intentional — it surfaces a schema
  drift early. Don't try to swallow it.
- **`anomaly_id` is per-request.** It's deterministic-enough for human
  eyeballing (`ANM-{date}-{idx}`) but two requests on the same day may
  produce overlapping IDs. The case system in Node.js should treat
  `anomaly_id` as opaque-scoped per agent — duplicate IDs across
  requests are OK because the case row carries its own UUID.
- **For the Node.js side:** the case-creation logic should key off
  `anomaly_id + agent_id + provider_id`, and may choose to skip
  re-creating a case for an existing composite cluster by inspecting
  `composite_signal.co_occurring_types`. That's an optimization on their
  side; not part of this chunk.