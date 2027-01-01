"""HTTP surface for registry first-seen observation-lag profiles."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_first_seen_lag_profile

router = APIRouter(prefix="/api/registry", tags=["registry"])


class SourceLagProfile(BaseModel):
    source: str
    servers: int
    scan_lag_p50_hours: float
    scan_lag_p95_hours: float
    assessment_lag_p50_hours: float
    never_assessed_ratio: float


class ObservationLagResponse(BaseModel):
    sources: list[SourceLagProfile]
    total: int


@router.get("/observation-lag", response_model=ObservationLagResponse)
def get_observation_lag(
    db: Session = Depends(get_session),
) -> ObservationLagResponse:
    return registry_first_seen_lag_profile(db)