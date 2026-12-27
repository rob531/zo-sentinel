"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_status_ageing

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class StatusCount(BaseModel):
    status: str
    count: int


class ReasonCount(BaseModel):
    reason_category: str
    count: int


class StatusAgeingResponse(BaseModel):
    days: int
    total: int
    by_status: list[StatusCount]
    open_median_age_days: float | None
    resolved_median_latency_days: float | None
    by_reason: list[ReasonCount]


@router.get("/status-ageing", response_model=StatusAgeingResponse)
def get_status_ageing_response(
    days: int = Query(30, ge=0),
    db: Session = Depends(get_session),
) -> StatusAgeingResponse:
    result = get_status_ageing(db, days=days)
    return StatusAgeingResponse(**result)