"""HTTP surface for the axis score age distribution service."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_score_age_distribution

router = APIRouter(prefix="/api", tags=["axis-score-age-distribution"])

BucketName = Literal["0-1d", "1-7d", "7-30d", "30-90d", "90d+"]


class AxisBucketCounts(BaseModel):
    buckets: dict[BucketName, int]


class AxisAgeDistribution(BaseModel):
    total: int
    stale: int
    buckets: dict[BucketName, int]


class AxisScoreAgeDistributionResponse(BaseModel):
    generated_at: datetime
    buckets: list[BucketName]
    axes: dict[str, AxisAgeDistribution]
    stale_ratio: float


@router.get(
    "/axis-score-age",
    response_model=AxisScoreAgeDistributionResponse,
)
def get_axis_score_age_distribution(
    db: Session = Depends(get_session),
) -> AxisScoreAgeDistributionResponse:
    result = axis_score_age_distribution(db)
    return AxisScoreAgeDistributionResponse.model_validate(result)