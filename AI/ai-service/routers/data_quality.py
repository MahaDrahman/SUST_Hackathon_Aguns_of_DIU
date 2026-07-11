"""Data quality router — refined plan §9.2 + §5.

GET /data-quality/feed-freshness      — current state of all providers
GET /data-quality/conflicts           — historical balance-conflict log
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, Query

from data_access import connection as db_connection
from models.enums import ProviderEnum
from models.schemas import (
    BalanceConflictEntry,
    DataQualityConflictsResponse,
    DataQualityFeedFreshnessResponse,
    ProviderFeedStatus,
)
from services import data_quality


router = APIRouter(prefix="/data-quality", tags=["data-quality"])


@router.get(
    "/feed-freshness",
    response_model=DataQualityFeedFreshnessResponse,
    summary="Adaptive-threshold feed freshness for every provider.",
)
def feed_freshness(conn=Depends(db_connection.get_connection)):
    providers: dict = {}
    raw_statuses = {}
    for pid in ProviderEnum:
        d = data_quality.compute_provider_feed_status(pid, conn)
        providers[pid] = ProviderFeedStatus.model_validate(d)
        raw_statuses[pid] = d["status"]
    cap = data_quality.compute_recommended_confidence_cap(raw_statuses)
    return DataQualityFeedFreshnessResponse(
        providers=providers,
        recommended_confidence_cap=cap,
    )


@router.get(
    "/conflicts",
    response_model=DataQualityConflictsResponse,
    summary="Recent balance-conflict log (read from Node.js's alerts table).",
)
def conflicts(
    limit: int = Query(50, ge=1, le=500),
    conn=Depends(db_connection.get_connection),
):
    rows = data_quality.list_recent_balance_conflicts(conn, limit)
    entries: List[BalanceConflictEntry] = []
    for r in rows:
        # The alert_id is a UUID; last_5_tx_ids isn't stored in the
        # alerts row in the standard schema — degrade gracefully.
        entries.append(
            BalanceConflictEntry(
                agent_id=r["agent_id"],
                provider_id=ProviderEnum(r["provider_id"]),
                expected_balance=r.get("expected_balance", 0.0),
                reported_balance=r.get("reported_balance", 0.0),
                diff_pct=r.get("diff_pct", 0.0),
                last_5_tx_ids=[],  # placeholder — Node.js can enrich
                detected_at=r["ts"],
            )
        )
    return DataQualityConflictsResponse(conflicts=entries)
