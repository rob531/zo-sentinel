"""HTTP surface for registry first-seen age cohort reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import first_seen_cohorts

router = APIRouter(prefix="/api/registry", tags=["registry"])


class CohortResponse(BaseModel):
    month: str
    total: int
    tiers: dict[str, int]


class FirstSeenCohortsResponse(BaseModel):
    months: int
    cohorts: list[CohortResponse]


@router.get("/first-seen-cohorts", response_model=FirstSeenCohortsResponse)
def get_first_seen_cohorts(
    months: int = Query(default=6),
    db: Session = Depends(get_session),
) -> FirstSeenCohortsResponse:
    window_months = min(max(months, 1), 36)
    cohorts = first_seen_cohorts(db, months=window_months)
    return FirstSeenCohortsResponse(months=window_months, cohorts=cohorts)