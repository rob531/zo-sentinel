"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_escalated_to_outcome


router = APIRouter(prefix="/api", tags=["escalated_to_outcome"])


class AxisItem(BaseModel):
    axis_name: str
    escalated_to: str
    rows: int
    servers: int


class EscalatedToItem(BaseModel):
    escalated_to: str
    rows: int
    servers: int
    tier_mix: Dict[str, int]


class EscalatedToOutcomeResponse(BaseModel):
    total_escalated: int
    by_axis: List[AxisItem]
    by_escalated_to: List[EscalatedToItem]


@router.get(
    "/axis/escalated-to-outcome",
    response_model=EscalatedToOutcomeResponse,
    summary="Aggregated escalated‑to‑outcome statistics",
)
def get_escalated_to_outcome_endpoint(
    db: Session = Depends(get_session),
) -> EscalatedToOutcomeResponse:
    data = get_escalated_to_outcome(db)
    return EscalatedToOutcomeResponse(**data)