"""HTTP surface for recently escalated axis scores."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import list_axis_escalations

router = APIRouter(prefix="/api/axes", tags=["axes"])


class AxisEscalation(BaseModel):
    server_id: str
    server_name: str
    current_risk_tier: str
    axis_name: str
    label: str | None = None
    p_top: float
    p_critical: float | None = None
    escalated_to: str
    scored_at: datetime


class AxisEscalationsResponse(BaseModel):
    days: int
    limit: int
    escalations: list[AxisEscalation]


@router.get("/escalations", response_model=AxisEscalationsResponse)
def get_axis_escalations(
    limit: int = 50,
    days: int = 7,
    db: Session = Depends(get_session),
) -> AxisEscalationsResponse:
    limit = max(1, min(200, limit))
    days = max(1, min(90, days))
    escalations = list_axis_escalations(db, limit=limit, days=days)
    return AxisEscalationsResponse(
        days=days,
        limit=limit,
        escalations=escalations,
    )