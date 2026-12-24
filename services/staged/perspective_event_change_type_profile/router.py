"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import change_type_profile

router = APIRouter(
    prefix="/api/profile",
    tags=["perspective-event-change-type-profile"],
)


class ChangeTypeSummary(BaseModel):
    change_type: str
    count: int
    distinct_servers: int
    distinct_perspectives: int
    first_seen: Optional[datetime]
    last_seen: Optional[datetime]


class TierTransition(BaseModel):
    old_tier: Optional[str]
    new_tier: Optional[str]
    count: int


class ChangeTypeProfileResponse(BaseModel):
    generated_at: datetime
    total_events: int
    by_change_type: list[ChangeTypeSummary]
    top_transitions: list[TierTransition]


@router.get(
    "/perspective-event-change-types",
    response_model=ChangeTypeProfileResponse,
)
def get_perspective_event_change_type_profile(
    db: Session = Depends(get_session),
    days: Optional[int] = Query(default=None, ge=1),
) -> ChangeTypeProfileResponse:
    profile = change_type_profile(db, days=days)
    return ChangeTypeProfileResponse(**profile)