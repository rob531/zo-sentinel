"""HTTP surface for the MCP server registry verdict cohort API."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import verdict_cohort_breakdown

router = APIRouter(prefix="/api", tags=["registry"])


class VerdictCohort(BaseModel):
    verdict: str
    count: int
    pct: float
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class RiskTierCohort(BaseModel):
    risk_tier: str
    count: int
    pct: float


class VerdictCohortResponse(BaseModel):
    total_servers: int
    verdict_cohorts: list[VerdictCohort]
    tier_cohorts: list[RiskTierCohort]
    generated_at: datetime


@router.get("/registry/verdict-cohort", response_model=VerdictCohortResponse)
def get_verdict_cohort(db: Session = Depends(get_session)) -> VerdictCohortResponse:
    return verdict_cohort_breakdown(db)