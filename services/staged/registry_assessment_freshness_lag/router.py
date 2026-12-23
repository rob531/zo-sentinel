"""HTTP surface for registry assessment freshness lag."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_lag_buckets


router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class FreshnessLagBucket(BaseModel):
    bucket: str
    count: int
    servers: list[Any]


class AssessmentFreshnessLagResponse(BaseModel):
    days: int
    buckets: list[FreshnessLagBucket]
    total: int


@router.get(
    "/assessment-freshness-lag",
    response_model=AssessmentFreshnessLagResponse,
)
def get_assessment_freshness_lag(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> AssessmentFreshnessLagResponse:
    result = compute_lag_buckets(db, days)
    buckets = result.get("buckets", [])
    total = result.get("total", sum(int(bucket.get("count", 0)) for bucket in buckets))

    return AssessmentFreshnessLagResponse(
        days=int(result.get("days", days)),
        buckets=[FreshnessLagBucket.model_validate(bucket) for bucket in buckets],
        total=int(total),
    )