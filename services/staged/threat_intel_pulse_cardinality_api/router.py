"""HTTP surface for threat-intel pulse cardinality reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import pulse_cardinality

router = APIRouter(prefix="/api", tags=["threat-intel"])


class PulseCardinalityResponse(BaseModel):
    pulse_ids: int
    pulse_names: int
    sources: int
    indicator_types: int
    total_refs: int
    aggregator_refs: int
    direct_refs: int
    oldest_pulse_created: str
    newest_pulse_created: str
    median_age_days: float


@router.get(
    "/threat-intel/pulse-cardinality",
    response_model=PulseCardinalityResponse,
)
def get_pulse_cardinality(
    db: Session = Depends(get_session),
) -> PulseCardinalityResponse:
    rows = db.execute(
        select(
            ThreatIntelRef.id,
            ThreatIntelRef.indicator_type,
            ThreatIntelRef.indicator_value,
            ThreatIntelRef.pulse_id,
            ThreatIntelRef.pulse_name,
            ThreatIntelRef.pulse_created,
            ThreatIntelRef.is_aggregator,
            ThreatIntelRef.source,
            ThreatIntelRef.fetched_at,
        )
    ).mappings().all()

    return PulseCardinalityResponse(
        **pulse_cardinality([dict(row) for row in rows])
    )