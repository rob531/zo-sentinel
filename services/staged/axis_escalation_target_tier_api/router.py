"""HTTP surface for escalation target and server risk-tier reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import escalation_target_tier_summary

router = APIRouter(prefix="/api", tags=["axis-escalation-target-tier"])


class TargetCount(BaseModel):
    target: str
    count: int


class AxisEscalationSummary(BaseModel):
    axis_name: str
    escalated_total: int
    by_target: list[TargetCount]
    unmapped_count: int


class ServerTierCount(BaseModel):
    risk_tier: str
    count: int


class EscalationTargetTierResponse(BaseModel):
    axes: list[AxisEscalationSummary]
    server_tier_mix: list[ServerTierCount]


@router.get(
    "/axis/escalation-target-tier",
    response_model=EscalationTargetTierResponse,
)
def get_escalation_target_tier(
    db: Session = Depends(get_session),
) -> EscalationTargetTierResponse:
    return EscalationTargetTierResponse(
        **escalation_target_tier_summary(db)
    )