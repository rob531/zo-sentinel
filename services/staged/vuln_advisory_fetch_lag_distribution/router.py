"""HTTP surface for vulnerability advisory fetch-lag distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import fetch_lag_distribution

router = APIRouter(prefix="/api", tags=["vuln"])


class LagHoursResponse(BaseModel):
    min: float | None
    median: float | None
    p90: float | None
    max: float | None


class BucketResponse(BaseModel):
    bucket: str
    count: int


class FeedLagResponse(BaseModel):
    feed: str
    advisories: int
    median_lag_hours: float | None
    max_lag_hours: float | None


class FetchLagDistributionResponse(BaseModel):
    advisories: int
    lag_hours: LagHoursResponse
    buckets: list[BucketResponse]
    by_feed: list[FeedLagResponse]


@router.get("/vuln/fetch-lag", response_model=FetchLagDistributionResponse)
def get_fetch_lag_distribution(
    db: Session = Depends(get_session),
) -> FetchLagDistributionResponse:
    return FetchLagDistributionResponse(**fetch_lag_distribution(db))