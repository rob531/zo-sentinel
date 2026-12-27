"""HTTP surface for the MCP axis-score escalation summary."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import summarize_axis_escalations

router = APIRouter(prefix="/api", tags=["mcp-axis-score-escalation"])


class AxisEscalationCount(BaseModel):
    axis_name: str
    escalated_to: str | None = None
    count: int


class TargetEscalationCount(BaseModel):
    escalated_to: str
    count: int


class RecentAxisEscalation(BaseModel):
    server_id: str
    name: str | None = None
    axis_name: str
    escalated_to: str | None = None
    scored_at: str


class AxisEscalationResponse(BaseModel):
    days: int
    total_escalations: int
    by_axis: list[AxisEscalationCount]
    by_target: list[TargetEscalationCount]
    recent: list[RecentAxisEscalation]
    generated_at: str


@router.get(
    "/axis/escalation",
    response_model=AxisEscalationResponse,
    summary="Summarise recent MCP LLM-axis escalation events",
)
def get_axis_escalation(
    days: int = Query(
        default=30,
        description="Number of days to include, clamped to the range 1..365.",
    ),
    db: Session = Depends(get_session),
) -> AxisEscalationResponse:
    clamped_days = max(1, min(365, days))
    return AxisEscalationResponse(**summarize_axis_escalations(db, clamped_days))