"""Registry verdict freshness ageing HTTP surface."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_registry_verdict_freshness_ageing

router = APIRouter(prefix="/api/registry", tags=["registry"])


class FreshnessBucket(BaseModel):
    label: str
    min_days: int
    max_days: int | None
    servers: int
    insufficient: int
    mean_trust_score: float


class FreshnessTotals(BaseModel):
    servers: int
    stale_over_90d: int
    median_age_days: float | None


class FreshnessAgeingResponse(BaseModel):
    buckets: list[FreshnessBucket]
    totals: FreshnessTotals


@router.get(
    "/verdict-freshness-ageing",
    response_model=FreshnessAgeingResponse,
)
def get_verdict_freshness_ageing(
    db: Session = Depends(get_session),
) -> FreshnessAgeingResponse:
    return get_registry_verdict_freshness_ageing(db)