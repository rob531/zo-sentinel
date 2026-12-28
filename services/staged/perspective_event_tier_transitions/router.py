"""HTTP surface for perspective event tier transition reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_tier_transitions as _get_tier_transitions
except ImportError:
    try:
        from .logic import get_perspective_event_tier_transitions as _get_tier_transitions
    except ImportError:
        try:
            from .logic import perspective_event_tier_transitions as _get_tier_transitions
        except ImportError:
            from .logic import tier_transition_summary as _get_tier_transitions

router = APIRouter(
    prefix="/api",
    tags=["perspective-events"],
)


class TierTransition(BaseModel):
    from_tier: str
    to_tier: str
    count: int


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class TierTransitionTotals(BaseModel):
    events: int
    perspectives: int
    servers: int
    unseen: int


class TierTransitionsResponse(BaseModel):
    transitions: list[TierTransition]
    change_types: list[ChangeTypeCount]
    totals: TierTransitionTotals


@router.get(
    "/perspective-events/tier-transitions",
    response_model=TierTransitionsResponse,
)
def get_perspective_event_tier_transitions(
    db: Session = Depends(get_session),
) -> TierTransitionsResponse:
    result = _get_tier_transitions(db)
    return TierTransitionsResponse.model_validate(result)