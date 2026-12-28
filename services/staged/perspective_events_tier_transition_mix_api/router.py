from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tier_transition_mix

router = APIRouter(prefix="/api", tags=["perspective-events"])


class TierTransition(BaseModel):
    old_tier: str | None
    new_tier: str | None
    count: int
    servers: int
    perspectives: int


class TierTransitionMixResponse(BaseModel):
    total: int
    transitions: list[TierTransition]


@router.get(
    "/perspectives/events/tier-transitions",
    response_model=TierTransitionMixResponse,
)
def get_tier_transition_mix(
    limit: int = Query(default=200, ge=1),
    db: Session = Depends(get_session),
) -> TierTransitionMixResponse:
    payload = tier_transition_mix(db, limit=limit)
    return TierTransitionMixResponse(**payload)