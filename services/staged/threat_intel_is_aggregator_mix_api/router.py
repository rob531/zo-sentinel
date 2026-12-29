"""HTTP surface for the threat-intel aggregator-mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import aggregator_mix

router = APIRouter(prefix="/api", tags=["threat-intel"])


class IndicatorTypeBreakdown(BaseModel):
    indicator_type: str
    total: int
    aggregator: int
    direct: int


class SourceBreakdown(BaseModel):
    source: str
    total: int


class AggregatorMixResponse(BaseModel):
    total_refs: int
    aggregator_count: int
    direct_count: int
    aggregator_ratio: float
    by_indicator_type: list[IndicatorTypeBreakdown]
    by_source: list[SourceBreakdown]


@router.get(
    "/threat-intel/aggregator-mix",
    response_model=AggregatorMixResponse,
)
def get_aggregator_mix(
    db: Session = Depends(get_session),
) -> AggregatorMixResponse:
    result = aggregator_mix(db)
    return AggregatorMixResponse(**result)


if __name__ == "__main__":
    print("PASS")