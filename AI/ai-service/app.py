# app.py
from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse

from models.schemas import (
    AblationResponse,
    AnomalyBatchRequest,
    AnomalyBatchResponse,
    AnomalyListResponse,
    CalibrationResponse,
    DataQualityConflictsResponse,
    DataQualityFeedFreshnessResponse,
    ErrorResponse,
    ForecastQuery,
    ForecastResponse,
    HealthResponse,
    LatencyResponse,
    LeadTimeResponse,
    MultiForecastResponse,
    NarrateRequest,
    NarrateResponse,
    PrecisionAtKResponse,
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
@app.get("/health",
         response_model=HealthResponse,
         responses={500: {"model": ErrorResponse}},
         tags=["meta"])
def health():
    return HealthResponse(
        status="ok",
        version="0.2.0",
        db_reachable=True,
        known_providers=[ProviderEnum.BKASH, ProviderEnum.NAGAD,
                          ProviderEnum.ROCKET, ProviderEnum.CASH],
    )


@app.get("/forecast/{agent_id}",
         response_model=MultiForecastResponse,
         tags=["forecast"])
def forecast_placeholder(query: ForecastQuery = Depends()):
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)
# ↑ replaced in chunk 05


@app.post("/forecast/batch",
          response_model=MultiForecastResponse,
          tags=["forecast"])
def forecast_batch_placeholder(query: ForecastQuery = Depends()):
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.post("/anomalies/detect",
          response_model=AnomalyListResponse,
          tags=["anomalies"])
def anomalies_detect_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/anomalies/{agent_id}",
         response_model=AnomalyListResponse,
         tags=["anomalies"])
def anomalies_get_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.post("/anomalies/batch",
          response_model=AnomalyBatchResponse,
          tags=["anomalies"])
def anomalies_batch_placeholder(body: AnomalyBatchRequest):
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/data-quality/feed-freshness",
         response_model=DataQualityFeedFreshnessResponse,
         tags=["data-quality"])
def data_quality_feed_freshness_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/data-quality/conflicts",
         response_model=DataQualityConflictsResponse,
         tags=["data-quality"])
def data_quality_conflicts_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.post("/narrate",
          response_model=NarrateResponse,
          tags=["narration"])
def narrate_placeholder(body: NarrateRequest):
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/metrics/lead-time",
         response_model=LeadTimeResponse,
         tags=["metrics"])
def metrics_lead_time_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/metrics/precision-at-k",
         response_model=PrecisionAtKResponse,
         tags=["metrics"])
def metrics_precision_at_k_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/metrics/calibration",
         response_model=CalibrationResponse,
         tags=["metrics"])
def metrics_calibration_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/metrics/ablation",
         response_model=AblationResponse,
         tags=["metrics"])
def metrics_ablation_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)


@app.get("/metrics/latency",
         response_model=LatencyResponse,
         tags=["metrics"])
def metrics_latency_placeholder():
    return JSONResponse({"error": "not implemented", "code": "NOT_IMPLEMENTED"},
                         status_code=501)
