"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_escalation_profile

router = APIRouter(prefix="/api", tags=["axis_score_escalation_profile"])


class AxisStat(BaseModel):
    axis_name: str
    total: int
    escalated: int
    escalation_pct: float = Field(..., description="Escalated / total as a percentage")


class EscalatedToStat(BaseModel):
    value: str
    count: int


class RuleVersionStat(BaseModel):
    decision_rule_version: str
    total: int
    escalated: int


class EscalationProfileResponse(BaseModel):
    total_scores: int
    by_axis: List[AxisStat]
    escalated_to: List[EscalatedToStat]
    by_rule_version: List[RuleVersionStat]
    unknown_axis_names: List[str]


@router.get(
    "/scores/escalations",
    response_model=EscalationProfileResponse,
    summary="Escalation profile for LLM axis scores",
)
def get_escalation_profile_endpoint(
    db: Session = Depends(get_session),
) -> EscalationProfileResponse:
    """
    Return a summary of how often LLM axis scores are escalated,
    grouped by axis, escalation target, and decision‑rule version.
    """
    data = get_escalation_profile(db)
    return EscalationProfileResponse(**data)