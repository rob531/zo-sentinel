"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import threat_intel_aggregator_flag_mix

router = APIRouter(
    prefix="/api/threat-intel/aggregator-flag-mix",
    tags=["threat-intel"],
)


class AggregatorFlagMixGroup(BaseModel):
    is_aggregator: bool
    indicators: int
    distinct_values: int
    sources: int
    latest_pulse_created: datetime | None = None


class AggregatorFlagMixResponse(BaseModel):
    groups: list[AggregatorFlagMixGroup]


@router.get("", response_model=AggregatorFlagMixResponse)
def get_aggregator_flag_mix(
    db: Session = Depends(get_session),
) -> AggregatorFlagMixResponse:
    result: Any = threat_intel_aggregator_flag_mix(db)
    groups = result.get("groups", []) if isinstance(result, dict) else result
    return AggregatorFlagMixResponse(groups=groups)