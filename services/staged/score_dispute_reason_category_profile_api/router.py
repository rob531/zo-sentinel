"""HTTP surface for score-dispute reason-category profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_reason_category_profile

router = APIRouter(
    prefix="/api/disputes/reason-categories",
    tags=["disputes", "reason-categories"],
)


class ReasonCategoryProfile(BaseModel):
    reason_category: str
    count: int
    open: int
    resolved: int
    avg_resolution_days: float | None


class ReasonCategoryProfileResponse(BaseModel):
    total: int
    categories: list[ReasonCategoryProfile]


@router.get(
    "",
    response_model=ReasonCategoryProfileResponse,
)
def get_reason_categories(
    db: Session = Depends(get_session),
) -> ReasonCategoryProfileResponse:
    profile = get_reason_category_profile(db)
    return ReasonCategoryProfileResponse(
        total=profile["total"],
        categories=[ReasonCategoryProfile(**category) for category in profile["categories"]],
    )