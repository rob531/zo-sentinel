"""HTTP surface for threat intelligence source profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_source_profile


router = APIRouter(prefix="/api", tags=["threat-intel"])


class SourceProfileEntry(BaseModel):
    source: str
    count: int
    aggregator_count: int
    distinct_indicators: int
    latest_fetched_at: str | None


class SourceProfileResponse(BaseModel):
    days: int
    total: int
    sources: list[SourceProfileEntry]


@router.get(
    "/threat-intel/source-profile",
    response_model=SourceProfileResponse,
)
def get_source_profile(
    days: int = Query(default=30),
    db: Session = Depends(get_session),
) -> SourceProfileResponse:
    bounded_days = max(1, min(365, days))
    result = compute_source_profile(db, bounded_days)
    return SourceProfileResponse(**result)