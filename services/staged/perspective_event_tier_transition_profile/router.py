"""HTTP surface for perspective event tier transition profiles."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import perspective_event_tier_transition_profile as _transition_profile
except ImportError:
    try:
        from .logic import get_transition_profile as _transition_profile
    except ImportError:
        try:
            from .logic import transition_profile as _transition_profile
        except ImportError:
            from .logic import build_transition_profile as _transition_profile

router = APIRouter(
    prefix="/api/perspectives/events",
    tags=["perspective-events"],
)


class TierTransition(BaseModel):
    old_tier: Optional[str]
    new_tier: Optional[str]
    count: int


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class PerspectiveEventCount(BaseModel):
    perspective_id: str
    name: str
    event_count: int


class TransitionProfileResponse(BaseModel):
    total_events: int
    unseen_events: int
    transitions: list[TierTransition]
    change_types: list[ChangeTypeCount]
    perspectives: list[PerspectiveEventCount]


@router.get("/transitions", response_model=TransitionProfileResponse)
def get_transitions(
    perspective_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> TransitionProfileResponse:
    return _transition_profile(db, perspective_id=perspective_id)