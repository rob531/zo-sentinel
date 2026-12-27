"""HTTP surface for the perspective events transition matrix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import transition_matrix

router = APIRouter(prefix="/api", tags=["perspectives"])


class TransitionEntry(BaseModel):
    old_tier: str
    new_tier: str
    count: int
    share_pct: float


class TierTotal(BaseModel):
    tier: str
    count: int


class TransitionMatrixResponse(BaseModel):
    days: int
    total_events: int
    transitions: list[TransitionEntry]
    tier_totals: list[TierTotal]
    generated_at: str


@router.get(
    "/perspectives/transitions",
    response_model=TransitionMatrixResponse,
)
def get_perspective_transitions(
    db: Session = Depends(get_session),
    days: int = Query(30, ge=1, le=365),
) -> TransitionMatrixResponse:
    return TransitionMatrixResponse(**transition_matrix(db, days))