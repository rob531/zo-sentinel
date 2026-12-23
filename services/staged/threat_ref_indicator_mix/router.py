"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import mix_threat_refs

router = APIRouter(prefix="/api", tags=["threat"])


class IndicatorTypeStat(BaseModel):
    indicator_type: str
    count: int
    distinct_values: int
    last_fetched_at: str


class SourceStat(BaseModel):
    source: str
    count: int
    aggregators: int


class MixResponse(BaseModel):
    days: int
    by_indicator_type: list[IndicatorTypeStat]
    by_source: list[SourceStat]
    total: int


@router.get("/threat/indicator-mix", response_model=MixResponse)
def get_indicator_mix(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> MixResponse:
    """Return a roll‑up of threat‑intel indicators."""
    data = mix_threat_refs(db, days)
    return MixResponse(**data)