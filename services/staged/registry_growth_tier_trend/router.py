"""router.py -- registry growth tier trend HTTP surface."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_registry_growth_tier_trend

router = APIRouter(prefix="/api/registry", tags=["registry"])


class GrowthTierPoint(BaseModel):
    date: str
    new_servers: int
    tier_counts: dict[str, int]


class GrowthTierTrendResponse(BaseModel):
    days: int
    series: list[GrowthTierPoint]


@router.get("/growth-tier-trend", response_model=GrowthTierTrendResponse)
def get_growth_tier_trend(
    days: int = 30,
    db: Session = Depends(get_session),
) -> GrowthTierTrendResponse:
    result = get_registry_growth_tier_trend(db, days)
    return GrowthTierTrendResponse(**result)