from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_escalation_target_profile

router = APIRouter(prefix="/api/axis", tags=["axis"])


class EscalationTarget(BaseModel):
    escalated_to: str
    count: int


class AxisEscalationProfile(BaseModel):
    axis_name: str
    escalated_count: int
    targets: list[EscalationTarget]


class AxisEscalationTargetProfileResponse(BaseModel):
    window_days: int
    generated_at: datetime
    axes: list[AxisEscalationProfile]
    total_escalated: int


@router.get(
    "/escalation-targets",
    response_model=AxisEscalationTargetProfileResponse,
)
def get_axis_escalation_target_profile(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AxisEscalationTargetProfileResponse:
    result = axis_escalation_target_profile(db, days)
    return AxisEscalationTargetProfileResponse.model_validate(result)