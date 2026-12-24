"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for API mounting and delegates read-only aggregation to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_indicator_distribution

router = APIRouter(
    prefix="/api",
    tags=["threat-intel"],
)


class IndicatorTypeCount(BaseModel):
    indicator_type: str
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class PulseCount(BaseModel):
    pulse_id: str
    pulse_name: str
    count: int


class FetchedAgeBucket(BaseModel):
    bucket: str
    count: int


class IndicatorDistributionResponse(BaseModel):
    total: int
    by_indicator_type: list[IndicatorTypeCount]
    by_source: list[SourceCount]
    aggregator_share: float
    top_pulses: list[PulseCount]
    fetched_age_buckets: list[FetchedAgeBucket]


@router.get(
    "/threat-intel/indicator-distribution",
    response_model=IndicatorDistributionResponse,
)
def indicator_distribution(
    db: Session = Depends(get_session),
) -> IndicatorDistributionResponse:
    return IndicatorDistributionResponse(
        **get_indicator_distribution(db)
    )