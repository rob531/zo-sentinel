from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import reason_category_profile

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class ReasonCategoryProfileItem(BaseModel):
    reason_category: str
    count: int
    open_count: int
    resolved_count: int
    pct_of_total: float
    median_resolution_hours: float | None


class ReasonCategoryProfileResponse(BaseModel):
    total: int
    categories: list[ReasonCategoryProfileItem]


@router.get(
    "/reason-category-profile",
    response_model=ReasonCategoryProfileResponse,
)
def get_reason_category_profile(
    db: Session = Depends(get_session),
) -> ReasonCategoryProfileResponse:
    profile = reason_category_profile(db)

    if isinstance(profile, dict):
        categories = profile.get("categories", [])
        total = profile.get(
            "total",
            sum(category["count"] for category in categories),
        )
    else:
        categories = profile
        total = sum(category["count"] for category in categories)

    return ReasonCategoryProfileResponse(
        total=total,
        categories=categories,
    )