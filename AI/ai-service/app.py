# app.py
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from models.schemas import (
    AnomalyListResponse,
    ErrorResponse,
    ForecastQuery,
    HealthResponse,
    MultiForecastResponse,
)
from models.enums import ProviderEnum

app = FastAPI(
    title="AI Service — Multi-Provider Agent Decision Support",
    version="0.2.0",
    description=(
        "Read-only analytics microservice for the multi-provider 'super agent' "
        "decision-support prototype. See chunks/00_INDEX.md for build order."
    ),
)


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
    return HealthResponse(
        status="ok",
        version="0.2.0",
        db_reachable=True,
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
from metrics.routers import metrics as metrics_router  # noqa: E402

app.include_router(forecast_router.router)
app.include_router(anomalies_router.router)
app.include_router(data_quality_router.router)
app.include_router(narrate_router.router)
app.include_router(metrics_router.router)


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
