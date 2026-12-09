"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_indicator_index

router = APIRouter(prefix="/api", tags=["threat_intel_indicator_index"])


class FilterModel(BaseModel):
    indicator_type: Optional[str] = None
    q: Optional[str] = None


class ByTypeModel(BaseModel):
    indicator_type: str
    count: int
    pulses: int


class ItemModel(BaseModel):
    id: int
    indicator_type: str
    indicator_value: str
    pulse_name: Optional[str] = None
    source: str
    is_aggregator: bool
    fetched_at: str


class IndicatorIndexResponse(BaseModel):
    days: int
    filters: FilterModel
    total: int
    by_type: List[ByTypeModel]
    items: List[ItemModel]


@router.get(
    "/threat-intel/indicators",
    response_model=IndicatorIndexResponse,
    summary="Retrieve threat intel indicator index",
)
def get_threat_intel_indicators(
    indicator_type: Optional[str] = Query(default=None, description="Filter by indicator type"),
    q: Optional[str] = Query(default=None, description="Case‑insensitive substring filter on indicator value or pulse name"),
    days: int = Query(default=90, ge=1, description="Number of days to look back from now based on fetched_at"),
    db: Session = Depends(get_session),
) -> IndicatorIndexResponse:
    result = get_indicator_index(
        db,
        indicator_type=indicator_type,
        q=q,
        days=days,
    )
    return IndicatorIndexResponse(**result)