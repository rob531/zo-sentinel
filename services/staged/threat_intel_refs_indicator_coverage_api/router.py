"""HTTP surface for threat-intelligence indicator coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import indicator_coverage_rollup

router = APIRouter(prefix="/api", tags=["threat-intel"])


class IndicatorTypeCoverage(BaseModel):
    indicator_type: str
    count: int
    aggregator_count: int
    distinct_sources: int


class IndicatorCoverageResponse(BaseModel):
    total: int
    distinct_indicator_types: int
    null_fetched_at: int
    by_indicator_type: list[IndicatorTypeCoverage]


@router.get(
    "/threat-intel/indicator-coverage",
    response_model=IndicatorCoverageResponse,
)
def get_indicator_coverage(
    db: Session = Depends(get_session),
) -> IndicatorCoverageResponse:
    return IndicatorCoverageResponse(**indicator_coverage_rollup(db))