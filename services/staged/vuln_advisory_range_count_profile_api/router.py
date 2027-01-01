"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting by the application. The route delegates all
vulnerability advisory range profiling to the real data layer.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import vuln_advisory_range_count_profile

router = APIRouter(prefix="/api/vuln", tags=["vuln"])


class RangeBucket(BaseModel):
    bucket: str
    count: int


class AdvisoryRangeProfileResponse(BaseModel):
    generated_at: str
    total_advisories: int
    range_buckets: list[RangeBucket]
    severity_counts: dict[str, int]
    feed_counts: dict[str, int]
    missing_range_count: int


@router.get(
    "/advisory-range-profile",
    response_model=AdvisoryRangeProfileResponse,
)
def get_advisory_range_profile(
    db: Session = Depends(get_session),
) -> AdvisoryRangeProfileResponse:
    profile = vuln_advisory_range_count_profile(db)
    return AdvisoryRangeProfileResponse(**profile)