"""HTTP surface for perspective tier-transition profiles."""
from __future__ import annotations

from typing import Mapping, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import tier_transition_profile as _tier_transition_profile
except ImportError:
    try:
        from .logic import get_tier_transition_profile as _tier_transition_profile
    except ImportError:
        from .logic import transition_profile as _tier_transition_profile

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class TierTransition(BaseModel):
    old_tier: Optional[str]
    new_tier: Optional[str]
    count: int
    server_count: int


class TierTransitionProfileResponse(BaseModel):
    days: int
    perspective_id: Optional[int]
    total_events: int
    transitions: list[TierTransition]
    seen_count: int
    unseen_count: int


@router.get(
    "/tier-transitions",
    response_model=TierTransitionProfileResponse,
)
def get_tier_transitions(
    days: int = Query(30, ge=1),
    perspective_id: Optional[int] = Query(None),
    db: Session = Depends(get_session),
) -> TierTransitionProfileResponse:
    profile: Mapping = _tier_transition_profile(db, days, perspective_id)
    return TierTransitionProfileResponse(
        days=days,
        perspective_id=perspective_id,
        total_events=profile["total_events"],
        transitions=[
            TierTransition(
                old_tier=item["old_tier"],
                new_tier=item["new_tier"],
                count=item["count"],
                server_count=item["server_count"],
            )
            for item in profile["transitions"]
        ],
        seen_count=profile["seen_count"],
        unseen_count=profile["unseen_count"],
    )