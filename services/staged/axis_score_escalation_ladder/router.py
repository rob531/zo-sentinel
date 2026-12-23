"""router.py -- HTTP surface for the axis_score_escalation_ladder service.

Thin wrapper that injects a real DB session via Depends(get_session) and
delegates all business logic to ``services.staged.axis_score_escalation_ladder.logic``.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_escalation_ladder

router = APIRouter(prefix="/api", tags=["axis_score_escalation_ladder"])


class EscalatedToItem(BaseModel):
    label: str
    count: int


class ByAxisItem(BaseModel):
    axis_name: str
    scored: int
    escalated: int
    escalation_rate: float = Field(..., description="Rounded to 4 decimal places")
    escalated_to: list[EscalatedToItem]


class EscalationLadderResponse(BaseModel):
    window_days: int
    total_scored: int
    escalated: int
    escalation_rate: float = Field(..., description="Rounded to 4 decimal places")
    by_axis: list[ByAxisItem]


@router.get(
    "/escalation-ladder",
    response_model=EscalationLadderResponse,
    summary="Escalation ladder statistics for LLM axis scores",
)
def get_escalation_ladder(
    days: int = Query(30, ge=1, description="Number of days in the look‑back window"),
    db: Session = Depends(get_session),
) -> EscalationLadderResponse:
    """
    Return aggregated escalation statistics for the past ``days`` days.
    """
    result = compute_escalation_ladder(db, days)
    return EscalationLadderResponse(**result)