"""HTTP surface for threat intelligence pulse-age profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_pulse_age_profile

router = APIRouter(
    prefix="/api/threat-intel",
    tags=["threat-intel"],
)


class AgeBand(BaseModel):
    band: str
    count: int


class IndicatorTypeCount(BaseModel):
    indicator_type: str
    count: int


class StalePulse(BaseModel):
    pulse_id: str
    pulse_name: str | None
    last_fetch: str
    age_days: float


class PulseAgeProfileResponse(BaseModel):
    days: int
    age_bands: list[AgeBand]
    by_indicator_type: list[IndicatorTypeCount]
    aggregator_share: float
    stale_pulses: list[StalePulse]


@router.get("/pulse-age", response_model=PulseAgeProfileResponse)
def get_pulse_age(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> PulseAgeProfileResponse:
    return PulseAgeProfileResponse(**get_pulse_age_profile(db, days))