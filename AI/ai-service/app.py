# app.py
import logging
import sqlite3

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from data_access.connection import get_db_path
from models.schemas import (
    AnomalyListResponse,
    ErrorResponse,
    ForecastQuery,
    HealthResponse,
    MultiForecastResponse,
)
from models.enums import ProviderEnum
from services.logging_config import configure_logging
from services.middleware import request_id_middleware


configure_logging()
logger = logging.getLogger("ai-service")


app = FastAPI(
    title="AI Service — Multi-Provider Agent Decision Support",
    version="1.0.0",
    description=(
        "Read-only analytics microservice for the multi-provider 'super agent' "
        "decision-support prototype. See chunks/00_INDEX.md for build order."
    ),
)


app.middleware("http")(request_id_middleware)


# Routers are added incrementally across chunks. Until then each route
# returns 501 — but they appear in /openapi.json so the Node.js team can
# see the contract taking shape.
@app.get(
    "/health",
    response_model=HealthResponse,
    responses={500: {"model": ErrorResponse}},
    tags=["meta"],
)
def health():
    """Liveness probe + DB reachability.

    Returns 200 with ``status="ok"`` even when the DB is unreachable —
    load balancers should still be able to route traffic. Operators can
    use ``db_reachable=False`` as a paging signal.
    """
    db_ok = False
    try:
        conn = sqlite3.connect(get_db_path())
        try:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("health_db_unreachable", extra={"db_path": get_db_path()})

    # Schema contract from chunk 02: status is always literal "ok"; DB
    # reachability is surfaced via db_reachable so callers can page on it
    # without an explicit status change (keeps LB routing simple).
    return HealthResponse(
        status="ok",
        version="1.0.0",
        db_reachable=db_ok,
        known_providers=[
            ProviderEnum.BKASH,
            ProviderEnum.NAGAD,
            ProviderEnum.ROCKET,
            ProviderEnum.CASH,
        ],
    )


from routers import forecast as forecast_router  # noqa: E402 — placed after app to avoid circular import
from routers import anomalies as anomalies_router  # noqa: E402
from routers import data_quality as data_quality_router  # noqa: E402
from routers import narrate as narrate_router  # noqa: E402
from routers import outcomes as outcomes_router  # noqa: E402 — Phase-7
from metrics.routers import metrics as metrics_router  # noqa: E402

app.include_router(forecast_router.router)
app.include_router(anomalies_router.router)
app.include_router(data_quality_router.router)
app.include_router(narrate_router.router)
app.include_router(outcomes_router.router)
app.include_router(metrics_router.router)


# Phase-7: warm the threshold cache once at boot so the first anomaly
# request doesn't pay the recompute cost. Best-effort — fail-soft if
# the DB is unreachable at startup.
try:
    from services import calibration as _calibration

    _boot = sqlite3.connect(get_db_path())
    try:
        _calibration.recompute_thresholds(_boot)
    finally:
        _boot.close()
except Exception as _warmup_err:  # pragma: no cover — non-fatal
    logger.warning("calibration_warmup_skipped", extra={"err": str(_warmup_err)})


@app.post("/forecast/batch", response_model=MultiForecastResponse, tags=["forecast"])
def forecast_batch_placeholder(query: ForecastQuery = Depends()):
    return JSONResponse(
        {"error": "not implemented", "code": "NOT_IMPLEMENTED"}, status_code=501
    )


@app.post("/anomalies/detect", response_model=AnomalyListResponse, tags=["anomalies"])
def anomalies_detect_placeholder():
    return JSONResponse(
        {"error": "not implemented", "code": "NOT_IMPLEMENTED"}, status_code=501
    )
