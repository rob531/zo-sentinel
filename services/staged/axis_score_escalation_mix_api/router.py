"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import escalation_mix

router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class AxisEscalationMix(BaseModel):
    axis_name: str
    escalated_count: int
    total: int
    escalated_to_mix: dict[str, int]


class EscalationOverall(BaseModel):
    escalated_count: int
    total: int


class EscalationMixResponse(BaseModel):
    by_axis: list[AxisEscalationMix]
    overall: EscalationOverall


@router.get("/escalation-mix", response_model=EscalationMixResponse)
def get_escalation_mix(
    axis_name: str | None = None,
    days: int | None = None,
    db: Session = Depends(get_session),
) -> EscalationMixResponse:
    result = escalation_mix(db, axis_name=axis_name, days=days)
    return EscalationMixResponse(**result)