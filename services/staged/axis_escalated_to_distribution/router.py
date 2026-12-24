"""HTTP surface for the axis escalation distribution service."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import escalated_to_distribution

router = APIRouter(prefix="/api/axes", tags=["axes"])

AxisName = Literal[
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
]


class EscalationTarget(BaseModel):
    escalated_to: str
    count: int


class AxisEscalation(BaseModel):
    axis_name: str
    axis_rows: int
    escalated: int
    escalation_rate: float
    targets: list[EscalationTarget]


class EscalatedToDistributionResponse(BaseModel):
    total_escalated: int
    escalated_servers: int
    by_axis: list[AxisEscalation]


@router.get(
    "/escalated-to",
    response_model=EscalatedToDistributionResponse,
)
def get_escalated_to_distribution(
    db: Session = Depends(get_session),
    axis: AxisName | None = Query(default=None),
) -> EscalatedToDistributionResponse:
    return escalated_to_distribution(db, axis)