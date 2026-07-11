"""Narration endpoint — refined plan §9.2 + §6."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from models.schemas import NarrateRequest, NarrateResponse
from services import narrate as narrate_service


router = APIRouter(prefix="/narrate", tags=["narrate"])


@router.post(
    "",
    response_model=NarrateResponse,
    summary="Fill a Bangla/English template with the provided vars.",
)
def narrate(req: NarrateRequest):
    if not req.template_key:
        raise HTTPException(status_code=400, detail="template_key is required")
    out = narrate_service.narrate(req.template_key, req.vars)
    return NarrateResponse(
        template_key=req.template_key,
        en=out["en"],
        bn=out["bn"],
    )
