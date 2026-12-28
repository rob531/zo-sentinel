"""HTTP surface for score-dispute reason-category mix reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import reason_category_mix

router = APIRouter(prefix="/api", tags=["mcp-score-disputes"])


class ReasonCategoryResponse(BaseModel):
    reason_category: str
    total: int
    open: int
    resolved: int
    proposed_tiers: dict[str, int]
    avg_resolution_hours: float | None


class ReasonCategoryMixResponse(BaseModel):
    total_disputes: int
    categories: list[ReasonCategoryResponse]


@router.get(
    "/disputes/reason-category-mix",
    response_model=ReasonCategoryMixResponse,
)
def get_reason_category_mix(
    db: Session = Depends(get_session),
) -> ReasonCategoryMixResponse:
    categories = reason_category_mix(db)
    category_rows = [ReasonCategoryResponse(**category) for category in categories]
    return ReasonCategoryMixResponse(
        total_disputes=sum(category.total for category in category_rows),
        categories=category_rows,
    )