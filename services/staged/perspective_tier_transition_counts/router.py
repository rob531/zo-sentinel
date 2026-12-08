"""HTTP surface for perspective tier transition counts."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tier_transition_counts

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class TierTransition(BaseModel):
    from_tier: str
    to_tier: str
    count: int


class PerspectiveTierTransitions(BaseModel):
    perspective_id: str
    event_count: int
    transitions: list[TierTransition]
    escalations: int
    de_escalations: int
    last_event_at: str


class TierTransitionCountsResponse(BaseModel):
    days: int
    perspectives: list[PerspectiveTierTransitions]


@router.get(
    "/tier-transitions",
    response_model=TierTransitionCountsResponse,
)
def get_tier_transition_counts(
    days: int = 30,
    db: Session = Depends(get_session),
) -> TierTransitionCountsResponse:
    result = tier_transition_counts(db, days=days)
    return TierTransitionCountsResponse(**result)