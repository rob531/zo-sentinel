"""router.py -- HTTP surface for threat_intel_aggregator_flag_distribution_api.

Thin wrapper that injects a real DB session via Depends(get_session) and
delegates to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import aggregator_flag_distribution


router = APIRouter(prefix="/api", tags=["threat-intel"])


class Bucket(BaseModel):
    indicator_type: str
    aggregator: int
    direct: int
    total: int
    source_count: int
    pct: float


class AggregatorFlagDistributionResponse(BaseModel):
    total: int
    buckets: list[Bucket]


@router.get(
    "/threat-intel/aggregator-flag-distribution",
    response_model=AggregatorFlagDistributionResponse,
)
def get_aggregator_flag_distribution(
    db: Session = Depends(get_session),
) -> AggregatorFlagDistributionResponse:
    result = aggregator_flag_distribution(db)
    return AggregatorFlagDistributionResponse(**result)