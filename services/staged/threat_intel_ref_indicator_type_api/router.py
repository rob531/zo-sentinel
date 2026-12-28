"""HTTP surface for the threat-intel indicator-type distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import get_indicator_type_distribution

router = APIRouter(prefix="/api", tags=["threat-intel"])


class IndicatorTypeCount(BaseModel):
    indicator_type: str
    count: int
    aggregator_count: int
    distinct_pulses: int


class IndicatorTypeDistributionResponse(BaseModel):
    total: int
    types: list[IndicatorTypeCount]


@router.get(
    "/threat-intel/indicator-types",
    response_model=IndicatorTypeDistributionResponse,
)
def get_indicator_types(
    db: Session = Depends(get_session),
) -> IndicatorTypeDistributionResponse:
    distribution = get_indicator_type_distribution(db)
    return IndicatorTypeDistributionResponse(
        total=distribution["total"],
        types=distribution["types"],
    )