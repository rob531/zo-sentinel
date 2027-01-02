from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import dispute_category_rollup

router = APIRouter(prefix="/api", tags=["disputes"])


class DisputeCategoryRollup(BaseModel):
    reason_category: str
    total: int
    by_status: dict[str, int]
    distinct_servers: int
    unresolved: int
    first_submitted_at: datetime | None
    last_submitted_at: datetime | None


class DisputeCategoryRollupResponse(BaseModel):
    generated_at: datetime
    total_disputes: int
    categories: list[DisputeCategoryRollup]


@router.get(
    "/disputes/by-category",
    response_model=DisputeCategoryRollupResponse,
)
def get_disputes_by_category(
    db: Session = Depends(get_session),
) -> DisputeCategoryRollupResponse:
    return dispute_category_rollup(db)