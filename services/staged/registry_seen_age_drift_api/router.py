"""HTTP surface for the registry seen-age drift service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import seen_age_drift

router = APIRouter(prefix="/api/registry", tags=["registry"])


class SourceSeenAgeDrift(BaseModel):
    registry_source: str
    servers: int
    median_seen_span_days: float
    p90_seen_span_days: float
    never_rescanned: int
    negative_drift: int


class SeenAgeDriftTotals(BaseModel):
    servers: int
    never_rescanned: int
    negative_drift: int


class SeenAgeDriftResponse(BaseModel):
    generated_at: datetime
    sources: list[SourceSeenAgeDrift]
    totals: SeenAgeDriftTotals


@router.get("/seen-age-drift", response_model=SeenAgeDriftResponse)
def get_seen_age_drift(db: Session = Depends(get_session)) -> SeenAgeDriftResponse:
    result = seen_age_drift(db)

    if hasattr(result, "model_dump"):
        payload = result.model_dump()
    elif hasattr(result, "dict"):
        payload = result.dict()
    else:
        payload = dict(result)

    payload.setdefault("generated_at", datetime.now(timezone.utc))
    return SeenAgeDriftResponse(**payload)