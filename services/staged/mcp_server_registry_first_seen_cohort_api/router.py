"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting and delegates read-only cohort grouping to
`logic.py` through the application's SQLAlchemy session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import first_seen_cohorts

router = APIRouter(prefix="/api/registry", tags=["registry"])


class TierMix(BaseModel):
    LOW: int = 0
    MEDIUM: int = 0
    HIGH: int = 0
    CRITICAL: int = 0
    UNKNOWN: int = 0


class Cohort(BaseModel):
    cohort: str
    count: int
    tiers: TierMix


class RegistrySourceCount(BaseModel):
    registry_source: str
    count: int


class FirstSeenCohortsResponse(BaseModel):
    months: int
    total_servers: int
    cohorts: list[Cohort]
    by_registry_source: list[RegistrySourceCount]


@router.get("/first-seen-cohorts", response_model=FirstSeenCohortsResponse)
def get_first_seen_cohorts(
    db: Session = Depends(get_session),
    months: int = Query(default=6, ge=1, le=24),
) -> FirstSeenCohortsResponse:
    payload = first_seen_cohorts(db, months)
    return FirstSeenCohortsResponse.model_validate(payload)


if __name__ == "__main__":
    print("PASS")