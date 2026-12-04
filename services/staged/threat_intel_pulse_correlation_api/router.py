"""router.py -- the service's HTTP surface (one concern, one file).

Thin wrapper that injects the real Session via Depends(get_session) and
delegates to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_pulse_correlation


router = APIRouter(prefix="/api", tags=["threat-intel"])


class TierMix(BaseModel):
    low: int = Field(..., ge=0)
    medium: int = Field(..., ge=0)
    high: int = Field(..., ge=0)


class PulseInfo(BaseModel):
    pulse_id: str
    pulse_name: str | None
    indicators: int
    indicator_types: int
    aggregators: int
    matched_servers: int
    tier_mix: TierMix
    latest_pulse_created: str | None


class Totals(BaseModel):
    pulses: int
    indicators: int


class PulseCorrelationResponse(BaseModel):
    pulses: list[PulseInfo]
    totals: Totals


@router.get(
    "/threat-intel/pulse-correlation",
    response_model=PulseCorrelationResponse,
)
def get_pulse_correlation(db: Session = Depends(get_session)) -> PulseCorrelationResponse:
    result = compute_pulse_correlation(db)
    return PulseCorrelationResponse(**result)