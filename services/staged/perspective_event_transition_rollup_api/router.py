"""HTTP surface for perspective event transition rollups."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import event_transition_rollup

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class ChangeTypeRollup(BaseModel):
    change_type: str
    count: int


class TransitionRollup(BaseModel):
    old_tier: str
    new_tier: str
    count: int


class PerspectiveEventRollup(BaseModel):
    perspective_id: str
    name: str
    events: int


class PerspectiveEventTransitionRollupResponse(BaseModel):
    days: int
    total_events: int
    by_change_type: list[ChangeTypeRollup]
    by_transition: list[TransitionRollup]
    perspectives: list[PerspectiveEventRollup]


@router.get(
    "/event-rollup",
    response_model=PerspectiveEventTransitionRollupResponse,
)
def get_event_transition_rollup(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=1, le=365),
    perspective_id: str | None = Query(default=None),
) -> PerspectiveEventTransitionRollupResponse:
    result = event_transition_rollup(
        db,
        days=days,
        perspective_id=perspective_id,
    )
    return PerspectiveEventTransitionRollupResponse(**result)