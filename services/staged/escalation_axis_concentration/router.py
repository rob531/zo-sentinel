"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The logic module must provide a function that returns the aggregated payload
# for the given DB session and day window.
from .logic import get_escalation_axis_concentration

router = APIRouter(prefix="/api", tags=["escalation_axis_concentration"])


class AxisInfo(BaseModel):
    axis_name: str
    total: int
    escalated: int
    escalation_rate: float = Field(..., description="Escalated / total, rounded to 4dp")
    mean_p_critical: float
    mean_p_danger: float
    top_escalated_to: Optional[str] = None


class EscalationAxisConcentrationResponse(BaseModel):
    days: int
    generated_at: datetime
    axes: List[AxisInfo]


@router.get(
    "/scoring/escalation-axis-concentration",
    response_model=EscalationAxisConcentrationResponse,
)
def get_concentration(
    days: int = Query(
        30,
        ge=1,
        le=365,
        description="Number of days to look back (default 30, max 365)",
    ),
    db: Session = Depends(get_session),
) -> EscalationAxisConcentrationResponse:
    """
    Return a dashboard view of LLM escalation concentration across risk axes.
    """
    payload = get_escalation_axis_concentration(db, days)

    # Ensure generated_at is timezone‑aware UTC ISO‑8601 string
    if isinstance(payload.get("generated_at"), str):
        generated_at = datetime.fromisoformat(payload["generated_at"])
    else:
        generated_at = payload.get("generated_at", datetime.now(timezone.utc))

    response = EscalationAxisConcentrationResponse(
        days=payload["days"],
        generated_at=generated_at,
        axes=[AxisInfo(**axis) for axis in payload["axes"]],
    )
    return response