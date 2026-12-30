"""HTTP surface for score-dispute tier-divergence reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_tier_divergence

router = APIRouter(prefix="/api", tags=["disputes"])


class TierDivergenceSummary(BaseModel):
    total: int
    agreeing: int
    diverging: int
    by_reason_category: dict[str, int]


class TierDivergenceRow(BaseModel):
    id: int
    server_id: str
    proposed_overall_risk: str
    current_risk_tier: str | None
    reason_category: str
    status: str
    created_at: datetime
    agrees: bool


class TierDivergenceResponse(BaseModel):
    summary: TierDivergenceSummary
    disputes: list[TierDivergenceRow]


@router.get(
    "/disputes/tier-divergence",
    response_model=TierDivergenceResponse,
)
def get_dispute_tier_divergence(
    db: Session = Depends(get_session),
    status: str = Query(default="open"),
) -> TierDivergenceResponse:
    result = get_tier_divergence(db, status)
    return TierDivergenceResponse(
        summary=result["summary"],
        disputes=result["disputes"],
    )