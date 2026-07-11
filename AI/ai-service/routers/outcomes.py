"""Phase-7: outcomes + calibration endpoints.

POST /outcomes
    Persists one human-decided outcome for a previously-emitted AI
    anomaly. Triggers a calibration recompute every Nth outcome to keep
    the in-memory threshold cache fresh without a hot-loop recompute.

GET /metrics/auto-calibration
    Returns the trailing-30-day per-detector outcome stats and the
    active threshold multipliers. Read by the admin calibration
    dashboard.

Note: this endpoint is intentionally named *auto-calibration* to avoid
clashing with the existing forecast-calibration endpoint at
``/metrics/calibration`` (chunk 13). They serve different purposes: the
forecast one measures p10-p90 coverage; this one measures analyst-
decided anomaly precision.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from fastapi import APIRouter, Depends, Query

from data_access import connection as db_connection
from data_access import repository
from models.schemas import (
    AutoCalibrationResponse,
    DetectorOutcomes,
    OutcomeAck,
    OutcomeIn,
)
from services import calibration as _calibration


router = APIRouter(tags=["outcomes"])


# Count of stored outcomes since the last recompute. Module-level so we
# can gate recompute work without keeping state in the DB. Reset by the
# recompute itself.
_OUTCOMES_SINCE_RECOMPUTE = 0
# Per the design plan: recompute every 20th outcome. Hard-coded for v1.
_RECOMPUTE_EVERY_N_OUTCOMES = 20


def _reset_outcome_counter_for_tests() -> None:
    """Test-only hook: zero the throttle counter so the next POST /outcomes
    call is treated as the first one in its cycle. The autouse fixture in
    conftest.py calls this between tests."""
    global _OUTCOMES_SINCE_RECOMPUTE
    _OUTCOMES_SINCE_RECOMPUTE = 0


def _maybe_recompute(conn) -> bool:
    """If we've crossed the throttle threshold since the last recompute,
    run calibration now and reset the counter. Returns True iff a
    recompute actually fired (useful for the API ack)."""
    global _OUTCOMES_SINCE_RECOMPUTE
    if _OUTCOMES_SINCE_RECOMPUTE < _RECOMPUTE_EVERY_N_OUTCOMES:
        return False
    _calibration.recompute_thresholds(conn)
    _OUTCOMES_SINCE_RECOMPUTE = 0
    return True


@router.post("/outcomes", response_model=OutcomeAck)
def post_outcome(
    body: OutcomeIn,
    conn=Depends(db_connection.get_connection),
):
    """Persist one human outcome for an emitted AI anomaly.

    Returns ``recomputed=True`` if this call crossed the throttle
    threshold and triggered a fresh calibration pass (so the caller
    can choose to re-fetch /metrics/calibration)."""
    global _OUTCOMES_SINCE_RECOMPUTE
    decided_at = body.decided_at or datetime.now(timezone.utc)
    decided_at_str = (
        decided_at.isoformat(sep=" ") if isinstance(decided_at, datetime) else str(decided_at)
    )
    repository.record_outcome(
        conn,
        anomaly_id=body.anomaly_id,
        outcome=body.outcome,
        decided_by=body.decided_by,
        decided_at=decided_at_str,
        agent_id=body.agent_id,
        provider_id=body.provider_id.value if body.provider_id else None,
        ai_type=body.ai_type,
        ai_score=body.ai_score,
        ai_version=body.ai_version,
    )
    _OUTCOMES_SINCE_RECOMPUTE += 1
    recomputed = _maybe_recompute(conn)
    cur = conn.execute(
        "SELECT COUNT(*) AS n FROM anomaly_outcomes "
        "WHERE decided_at >= datetime('now', '-30 days')"
    )
    total_30d = int(cur.fetchone()["n"])
    return OutcomeAck(
        ok=True,
        recomputed=recomputed,
        total_outcomes_30d=total_30d,
    )


@router.get("/metrics/auto-calibration", response_model=AutoCalibrationResponse)
def get_auto_calibration(
    lookback_days: int = Query(30, ge=1, le=365),
    conn=Depends(db_connection.get_connection),
):
    """Return 30-day per-detector outcomes and the active multipliers."""
    outcomes: Dict[str, Dict[str, int]] = repository.outcomes_by_detector(
        conn, lookback_days=lookback_days
    )
    active: Dict[str, float] = repository.get_active_thresholds(conn)
    rows: list[DetectorOutcomes] = []
    total_outcomes = 0
    # Stable iteration: union of detector keys present in outcomes and
    # those present in active_thresholds (so even detectors with 0
    # outcomes this cycle still show their current multiplier).
    for det in sorted(set(outcomes.keys()) | set(active.keys())):
        stats = outcomes.get(det, {"total": 0, "confirmed": 0,
                                    "false_positive": 0, "inconclusive": 0})
        prec = (
            round(stats["confirmed"] / stats["total"], 3)
            if stats["total"] >= 10
            else None
        )
        rows.append(
            DetectorOutcomes(
                detector=det,
                confirmed=stats["confirmed"],
                false_positive=stats["false_positive"],
                inconclusive=stats["inconclusive"],
                total=stats["total"],
                precision_at_10=prec,
                multiplier=active.get(det, 1.0),
            )
        )
        total_outcomes += stats["total"]
    # The recompute timestamp is the max of computed_at across all rows.
    cur = conn.execute(
        "SELECT MAX(computed_at) AS last_at FROM active_thresholds"
    )
    row = cur.fetchone()
    last_at_str = row["last_at"] if row else None
    last_at = (
        datetime.fromisoformat(last_at_str).replace(tzinfo=timezone.utc)
        if last_at_str
        else None
    )
    # Auto-tuning is "active" only when at least one detector has ≥10
    # outcomes AND at least one multiplier has drifted from 1.0.
    auto_active = (
        any(r.total >= 10 for r in rows)
        and any(abs(r.multiplier - 1.0) > 0.01 for r in rows)
    )
    return AutoCalibrationResponse(
        outcomes_30d=rows,
        active_thresholds=active,
        last_recomputed_at=last_at,
        auto_tuning_active=auto_active,
        total_outcomes=total_outcomes,
    )