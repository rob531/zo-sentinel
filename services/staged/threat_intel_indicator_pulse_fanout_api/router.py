"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef

from .logic import indicator_pulse_fanout

router = APIRouter(prefix="/api/intel", tags=["threat-intel"])


class IndicatorFanout(BaseModel):
    indicator_type: str
    indicator_value: str
    pulse_count: int
    pulse_ids: list[str]
    is_aggregator: bool
    first_fetched: datetime | None
    last_fetched: datetime | None


class IndicatorPulseFanoutResponse(BaseModel):
    total_refs: int
    multi_pulse_count: int
    indicators: list[IndicatorFanout]


@router.get(
    "/indicator-pulse-fanout",
    response_model=IndicatorPulseFanoutResponse,
)
def get_indicator_pulse_fanout(
    db: Session = Depends(get_session),
) -> IndicatorPulseFanoutResponse:
    return IndicatorPulseFanoutResponse(**indicator_pulse_fanout(db))