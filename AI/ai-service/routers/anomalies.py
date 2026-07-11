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

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException

from data_access import connection as db_connection
from models.enums import ProviderEnum
from models.schemas import (
    Anomaly,
    AnomalyBatchResponse,
    AnomalyListResponse,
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


def _wrap_anomaly(
    raw: Dict,
    agent_id: str,
    provider_id: ProviderEnum,
    idx: int,
    now: datetime,
) -> Dict:
    """Add the schema-level invariants detectors don't carry:
    anomaly_id, agent_id, provider_id, detected_at, advisory_only=true.

    Returned dict is valid input to Anomaly.model_validate.
    """
    out = dict(raw)
    out["anomaly_id"] = (
        out.get("anomaly_id") or f"ANM-{now.strftime('%Y%m%d')}-{idx:03d}"
    )
    out["agent_id"] = agent_id
    out["provider_id"] = provider_id
    out["advisory_only"] = True
    out["detected_at"] = now
    return out


def _run_all_detectors(
    conn,
    agent_id: str,
    provider_id: ProviderEnum,
    now: datetime,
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


def _run_for_agent(conn, agent_id: str, now: datetime) -> List[Anomaly]:
    all_raw: List[Dict] = []
    idx = 0
    for pid in ProviderEnum:
        for raw in _run_all_detectors(conn, agent_id, pid, now):
            wrapped = _wrap_anomaly(raw, agent_id, pid, idx, now)
            all_raw.append(wrapped)
            idx += 1
    combined = anomaly_service.combine_anomalies(all_raw, now=now)
    return [Anomaly.model_validate(a) for a in combined]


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
    now = datetime.now(timezone.utc)
    anomalies = _run_for_agent(conn, agent_id, now)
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
    now = datetime.now(timezone.utc)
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
    body: dict,
    conn=Depends(db_connection.get_connection),
):
    agent_ids: List[str] = body.get("agent_ids", [])
    if not agent_ids:
        raise HTTPException(status_code=400, detail="agent_ids is required")
    if len(agent_ids) > 200:
        raise HTTPException(
            status_code=400,
            detail="batch size > 200; paginate or constrain",
        )

    now = datetime.now(timezone.utc)
    results: Dict[str, AnomalyListResponse] = {}
    for aid in agent_ids:
        anomalies = _run_for_agent(conn, aid, now)
        results[aid] = AnomalyListResponse(agent_id=aid, anomalies=anomalies)

    return AnomalyBatchResponse(results=results)
