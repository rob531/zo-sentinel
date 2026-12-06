"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the FastAPI application to mount. Injects the real
application Session and delegates cohort aggregation to `logic.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import first_seen_cohort_tier_rollup

router = APIRouter(prefix="/api", tags=["registry"])


class CohortTierRollup(BaseModel):
    cohort: str
    total: int
    tiers: dict[str, int]
    avg_trust_score: float


class CohortTierTotals(BaseModel):
    servers: int
    by_tier: dict[str, int]


class FirstSeenCohortTierRollupResponse(BaseModel):
    months: int
    generated_at: str
    cohorts: list[CohortTierRollup]
    totals: CohortTierTotals


@router.get(
    "/registry/first-seen-cohort-tiers",
    response_model=FirstSeenCohortTierRollupResponse,
)
def get_first_seen_cohort_tier_rollup(
    months: int = Query(6, ge=0),
    db: Session = Depends(get_session),
) -> FirstSeenCohortTierRollupResponse:
    result = first_seen_cohort_tier_rollup(db, months)
    return FirstSeenCohortTierRollupResponse.model_validate(result)


__all__ = [
    "CohortTierRollup",
    "CohortTierTotals",
    "FirstSeenCohortTierRollupResponse",
    "router",
]