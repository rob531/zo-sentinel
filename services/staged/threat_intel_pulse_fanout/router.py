"""HTTP surface for the threat-intel pulse fanout service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import get_threat_intel_pulse_fanout

router = APIRouter(prefix="/api", tags=["threat-intel-pulse-fanout"])


class PulseFanoutEntry(BaseModel):
    pulse_id: str
    pulse_name: str
    indicator_count: int
    indicator_type_count: int
    first_seen: str
    last_seen: str


class FanoutBucket(BaseModel):
    bucket: str
    count: int


class ThreatIntelPulseFanoutResponse(BaseModel):
    total_refs: int
    pulses: list[PulseFanoutEntry]
    fanout_buckets: list[FanoutBucket]


@router.get(
    "/threat-intel/pulse-fanout",
    response_model=ThreatIntelPulseFanoutResponse,
)
def threat_intel_pulse_fanout(
    db: Session = Depends(get_session),
) -> ThreatIntelPulseFanoutResponse:
    return get_threat_intel_pulse_fanout(db)