"""HTTP surface for dispute tier-shift impact reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_dispute_tier_shift_impact

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class TierShift(BaseModel):
    from_tier: str | None
    to_tier: str | None
    count: int


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class DisputeImpactResponse(BaseModel):
    window_days: int
    total: int
    by_status: dict[str, int]
    resolution_rate: float
    tier_shifts: list[TierShift]
    top_reason_categories: list[ReasonCategoryCount]


@router.get("/impact", response_model=DisputeImpactResponse)
def get_impact(
    window_days: int = 30,
    status: str | None = None,
    db: Session = Depends(get_session),
) -> DisputeImpactResponse:
    return DisputeImpactResponse(
        **get_dispute_tier_shift_impact(
            db,
            window_days=window_days,
            status=status,
        )
    )