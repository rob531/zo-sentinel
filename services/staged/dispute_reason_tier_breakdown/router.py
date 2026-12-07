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

from .logic import reason_tier_breakdown

router = APIRouter(prefix="/api", tags=["dispute_reason_tier_breakdown"])


class ReasonBreakdownItem(BaseModel):
    reason_category: str
    count: int
    open_count: int
    resolved_count: int


class TierBreakdownItem(BaseModel):
    risk_tier: str
    count: int
    avg_age_days: float


class ReasonTierBreakdownResponse(BaseModel):
    total: int
    by_reason: list[ReasonBreakdownItem]
    by_tier: list[TierBreakdownItem]
    top_categories: list[str]


@router.get(
    "/disputes/reason-tier-breakdown",
    response_model=ReasonTierBreakdownResponse,
)
def get_reason_tier_breakdown(
    db: Session = Depends(get_session),
) -> ReasonTierBreakdownResponse:
    payload = reason_tier_breakdown(db)
    return ReasonTierBreakdownResponse(**payload)