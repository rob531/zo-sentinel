"""HTTP surface for escalation transition reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import get_escalation_transitions

router = APIRouter(prefix="/api/scoring", tags=["scoring"])


class EscalationTransition(BaseModel):
    from_axis: str
    to_axis: str
    count: int


class EscalationTotals(BaseModel):
    escalated: int
    not_escalated: int


class ModelEscalationTotals(BaseModel):
    model_version: str
    escalated: int
    total: int


class EscalationTransitionsResponse(BaseModel):
    days: int
    transitions: list[EscalationTransition]
    totals: EscalationTotals
    by_model: list[ModelEscalationTotals]


@router.get(
    "/escalation-transitions",
    response_model=EscalationTransitionsResponse,
)
def get_escalation_transitions_response(
    days: int = Query(default=30, ge=1, le=3650),
    db: Session = Depends(get_session),
) -> EscalationTransitionsResponse:
    result = get_escalation_transitions(db, days)
    return EscalationTransitionsResponse(
        days=days,
        transitions=[EscalationTransition(**item) for item in result["transitions"]],
        totals=EscalationTotals(**result["totals"]),
        by_model=[ModelEscalationTotals(**item) for item in result["by_model"]],
    )