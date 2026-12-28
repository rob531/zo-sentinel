"""HTTP surface for threat-intelligence indicator summaries."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import top_indicators

router = APIRouter(prefix="/api/threat-intel/indicators", tags=["threat-intel"])


class TopIndicatorValue(BaseModel):
    value: str
    count: int


class IndicatorTypeSummary(BaseModel):
    indicator_type: str
    indicators: int
    pulses: int
    aggregator_indicators: int
    top_values: list[TopIndicatorValue]


class TopIndicatorsResponse(BaseModel):
    total_types: int
    total_indicators: int
    types: list[IndicatorTypeSummary]


@router.get("/top", response_model=TopIndicatorsResponse)
def get_top_indicators(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_session),
) -> TopIndicatorsResponse:
    return top_indicators(db, limit=limit)