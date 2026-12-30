"""HTTP surface for ranked threat-intelligence pulses."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef as ThreatIntelRef

from .logic import rank_pulses

router = APIRouter(prefix="/api", tags=["threat-intel"])


class Pulse(BaseModel):
    pulse_id: str
    pulse_name: str | None
    pulse_created: str | None
    ref_count: int
    distinct_indicator_types: int
    distinct_indicator_values: int
    is_aggregator: bool


class PulseRankResponse(BaseModel):
    pulses: list[Pulse]


@router.get("/threat-intel/pulses", response_model=PulseRankResponse)
def get_ranked_pulses(
    limit: int = Query(default=25, ge=1),
    db: Session = Depends(get_session),
) -> PulseRankResponse:
    pulses = rank_pulses(db, limit=limit)
    ranked = sorted(pulses, key=lambda pulse: pulse["ref_count"], reverse=True)
    return PulseRankResponse(pulses=ranked)