"""Anomaly endpoints — refined plan §9.2 + §4.

Single agent endpoint runs all 12 detectors across all 4 scopes
(bkash, nagad, rocket, cash), runs combine_anomalies, attaches the
bilingual advisory (narrative + follow-up action), and returns the
result with all the schema-level invariants bolted on.

The router is the ONE place that adds:
  - advisory_only = True
  - anomaly_id (per anomaly, deterministic from type + provider + index)
  - detected_at = now
  - advisory (bilingual narrative + FollowupAction resolved via the
    response map)
The detectors themselves return data only.

"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException

from data_access import connection as db_connection
from data_access import repository
from models.enums import ProviderEnum, RegimeEnum
from models.schemas import (
    Anomaly,
    AnomalyAdvisory,
    AnomalyBatchResponse,
    AnomalyListResponse,
    BilingualText,
    FollowupAction,
)
from services import anomaly as anomaly_service
from services import response_map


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
    """Run all 13 detectors + combiner for one (agent, provider).

    Detectors 1-8 are the core MFS detectors (per-provider). Detectors
    9-13 are Bangladesh-specific unsupervised detectors that map to the
    five fraud typologies we cannot catch with the core set:

      9.  COUNTERPARTY_CONCENTRATION  — gambling proxies, mules, pass-through
      10. BEHAVIORAL_DISTANCE         — identity theft, sudden deviation
      11. MULTI_ACCOUNT_LINKAGE       — multi-accounting, identity rings
      12. GRAPH_COMMUNITY             — fraud networks, network panic
      13. POST_FLAG_CHURN             — contagion response after escalation

    Each respects the (agent, provider) WHERE scope via repository
    helpers. Phase-6: VELOCITY_SPIKE and REPEATED_AMOUNT widen their
    thresholds by 1.5× when the forecaster has reported
    RegimeEnum.VOLATILE for this (agent, provider); all other detectors
    are regime-agnostic by design.
    """
    # Look up the latest logged regime for this (agent, provider). The
    # safe default is NORMAL so older code paths keep their behaviour.
    try:
        regime_str = repository.latest_regime_for_agent(conn, agent_id, provider_id)
        regime = RegimeEnum(regime_str) if regime_str else RegimeEnum.NORMAL
    except (ValueError, KeyError):
        regime = RegimeEnum.NORMAL

    raw_results: List[Dict] = []
    # ---- Core MFS detectors (Patterns 1-8) ----
    raw_results.extend(
        anomaly_service.detect_velocity(conn, agent_id, provider_id, now, regime)
    )
    raw_results.extend(
        anomaly_service.detect_repeated_amounts(conn, agent_id, provider_id, now, regime)
    )
    raw_results.extend(
        anomaly_service.detect_balance_conflict(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_failure_rate(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_circular_activity(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_implausible_travel(conn, agent_id, provider_id, now)
    )
    raw_results.extend(anomaly_service.detect_fan_in(conn, agent_id, provider_id, now))
    raw_results.extend(
        anomaly_service.detect_ratio_drift(conn, agent_id, provider_id, now)
    )
    # ---- Bangladesh-specific unsupervised detectors (Patterns 11-15) ----
    raw_results.extend(
        anomaly_service.detect_counterparty_concentration(
            conn, agent_id, provider_id, now
        )
    )
    raw_results.extend(
        anomaly_service.detect_behavioral_distance(
            conn, agent_id, provider_id, now
        )
    )
    raw_results.extend(
        anomaly_service.detect_multi_account_linkage(
            conn, agent_id, provider_id, now
        )
    )
    raw_results.extend(
        anomaly_service.detect_graph_community(conn, agent_id, provider_id, now)
    )
    raw_results.extend(
        anomaly_service.detect_post_flag_churn(conn, agent_id, provider_id, now)
    )
    return raw_results


def _build_advisory(anomaly: Anomaly) -> AnomalyAdvisory:
    """Resolve the bilingual narrative + followup action for one
    anomaly using the structured response map.

    Builds template vars from the anomaly's evidence dict so narrative
    templates that reference $count / $volume / $window etc. render
    with concrete numbers. Missing vars are silently dropped
    (string.Template.safe_substitute).
    """
    extra = anomaly.evidence.extra if anomaly.evidence else {}
    vars: Dict[str, object] = {
        "count": extra.get("count", ""),
        "window": extra.get("window_minutes", ""),
        "window_hours": extra.get("window_hours", ""),
        "volume": extra.get("total_amount_bdt", extra.get("total", "")),
        "z_score": round(extra.get("z_score", 0.0), 1)
        if extra.get("z_score") is not None
        else "",
        "ratio": round(extra.get("ratio", 0.0), 1)
        if extra.get("ratio") is not None
        else "",
        "sample_count": extra.get("sample_count", ""),
        "shift": round(extra.get("ratio_shift", 0.0), 1)
        if extra.get("ratio_shift") is not None
        else "",
        "days": extra.get("consecutive_days", ""),
        "baseline": round(extra.get("baseline_mean_ratio", 0.0), 2)
        if extra.get("baseline_mean_ratio") is not None
        else "",
        "current": round(extra.get("current_ratio", 0.0), 2)
        if extra.get("current_ratio") is not None
        else "",
        "count_a": extra.get("count_a_to_b", ""),
        "count_b": extra.get("count_b_to_a", ""),
        "total": extra.get("total_volume_bdt", ""),
        "senders": extra.get("distinct_senders", ""),
        "amount": extra.get("amount_bucket_bdt", ""),
        "accounts": extra.get("distinct_accounts", ""),
        "diff_pct": (
            f"{extra.get('diff_pct', 0.0):.1%}"
            if extra.get("diff_pct") is not None
            else ""
        ),
        "from_zone": extra.get("from_zone", ""),
        "to_zone": extra.get("to_zone", ""),
        "distance": extra.get("distance_km", ""),
        "delta": extra.get("delta_minutes", ""),
        "speed": extra.get("speed_kmh", ""),
        "providers": ", ".join(extra.get("providers", [])),
        "cooccurrences": extra.get("cooccurrences", ""),
        "zone": extra.get("last_zone", ""),
        "customer": extra.get("customer_id", ""),
        # ---- Bangladesh-specific detector template vars ----
        "subtype": extra.get("subtype", ""),
        "gini": extra.get("gini_outgoing", ""),
        "median_respend_minutes": extra.get("median_respend_minutes", ""),
        "pass_through_count": extra.get("pass_through_counterparty_count", ""),
        "sigma_max": extra.get("sigma_max", ""),
        "mean_amount": extra.get("feature_vector_mean", {}).get("amount", ""),
        "std_amount": extra.get("feature_vector_std", {}).get("amount", ""),
        "typical_hour": extra.get("feature_vector_mean", {}).get("hour", ""),
        "cold_start": "yes" if extra.get("cold_start") else "no",
        "jaccard": extra.get("jaccard", ""),
        "co_activity": extra.get("co_activity_count", ""),
        "shared_cp": extra.get("shared_counterparty_count", ""),
        "community_size": extra.get("community_size", ""),
        "bridge_fraction": (
            f"{extra.get('bridge_fraction', 0.0):.0%}"
            if extra.get("bridge_fraction") is not None
            else ""
        ),
        "internal_degree": extra.get("internal_degree", ""),
        "external_degree": extra.get("external_degree", ""),
        "density": extra.get("density", ""),
        "watched_account": (
            (extra.get("watched_account", "") or "")[:8] + "…"
            if extra.get("watched_account")
            else ""
        ),
        "trigger_alert_id": extra.get("trigger_alert_id", ""),
        "activity_drop_pct": (
            f"{extra.get('activity_drop_pct', 0.0):.0%}"
            if extra.get("activity_drop_pct") is not None
            else ""
        ),
        "exit_amount_bdt": extra.get("exit_amount_bdt", ""),
    }
    out = response_map.lookup(
        anomaly.type, anomaly.severity, anomaly.recommendation, vars
    )
    followup = out["followup"]
    return AnomalyAdvisory(
        narrative=BilingualText(en=out["narrative_en"], bn=out["narrative_bn"]),
        followup=FollowupAction(
            action=response_map.FollowupActionEnum(out["followup_action"]),
            label=BilingualText(en=followup["label_en"], bn=followup["label_bn"]),
            instructions=BilingualText(
                en=followup["instructions_en"], bn=followup["instructions_bn"]
            ),
            estimated_response_minutes=followup["estimated_response_minutes"],
        ),
    )


def _run_for_agent(conn, agent_id: str, now: datetime) -> List[Anomaly]:
    all_raw: List[Dict] = []
    idx = 0
    for pid in ProviderEnum:
        for raw in _run_all_detectors(conn, agent_id, pid, now):
            wrapped = _wrap_anomaly(raw, agent_id, pid, idx, now)
            all_raw.append(wrapped)
            idx += 1
    combined = anomaly_service.combine_anomalies(all_raw, now=now)
    anomalies = [Anomaly.model_validate(a) for a in combined]
    for a in anomalies:
        a.advisory = _build_advisory(a)
    return anomalies


# -----------------------------
# Endpoints
# -----------------------------
@router.get(
    "/{agent_id}",
    response_model=AnomalyListResponse,
    summary="All 13 detectors across all four provider scopes for one agent.",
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
    summary="All 13 detectors restricted to one provider scope.",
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
    for a in anomalies:
        a.advisory = _build_advisory(a)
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
