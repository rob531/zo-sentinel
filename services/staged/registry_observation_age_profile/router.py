"""HTTP surface for the registry observation-age profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import observation_age_profile

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class ObservationAgeBand(BaseModel):
    band: str
    servers: int
    scan_count_total: int
    never_scanned: int
    no_verdict: int


class ObservationAgeProfileResponse(BaseModel):
    total_servers: int
    bands: list[ObservationAgeBand]


@router.get(
    "/observation-age-profile",
    response_model=ObservationAgeProfileResponse,
)
def get_observation_age_profile(
    db: Session = Depends(get_session),
) -> ObservationAgeProfileResponse:
    profile = observation_age_profile(db)
    return ObservationAgeProfileResponse(**profile)