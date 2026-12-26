"""router.py -- HTTP surface for axis_score_escalated_flag_api.

Thin wrapper that injects a real SQLAlchemy Session via Depends(get_session)
and delegates all business logic to services.staged.axis_score_escalated_flag_api.logic.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import escalated_flag_summary

router = APIRouter(prefix="/api", tags=["axis_score_escalated_flag_api"])


class ByAxis(BaseModel):
    axis_name: str
    total: int
    escalated: int
    rate: float


class EscalatedTo(BaseModel):
    escalated_to: str
    count: int


class EscalatedResponse(BaseModel):
    days: int
    total_scores: int
    escalated: int
    escalated_rate: float
    by_axis: list[ByAxis]
    escalated_to: list[EscalatedTo]


@router.get("/axis-scores/escalated", response_model=EscalatedResponse)
def get_escalated_flag(
    days: int,
    db: Session = Depends(get_session),
) -> EscalatedResponse:
    """Return escalation statistics for the last ``days`` days."""
    result = escalated_flag_summary(db, days)
    return EscalatedResponse(**result)