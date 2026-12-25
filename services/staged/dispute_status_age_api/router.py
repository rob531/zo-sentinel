"""HTTP surface for the dispute status and age summary service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import summarize_dispute_status_age

router = APIRouter(prefix="/api", tags=["disputes"])


class StatusAgeSummary(BaseModel):
    status: str
    count: int
    oldest_created_at: str | None
    median_age_days: float | None
    unresolved_count: int


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class AgeBucketCount(BaseModel):
    bucket: str
    count: int


class DisputeStatusAgeResponse(BaseModel):
    total: int
    by_status: list[StatusAgeSummary]
    by_reason_category: list[ReasonCategoryCount]
    age_buckets: list[AgeBucketCount]
    generated_at: str


@router.get(
    "/disputes/status-age",
    response_model=DisputeStatusAgeResponse,
)
def get_dispute_status_age(
    status: str | None = Query(default=None),
    max_age_days: int = Query(default=90),
    db: Session = Depends(get_session),
) -> DisputeStatusAgeResponse:
    return summarize_dispute_status_age(
        db,
        status=status,
        max_age_days=max_age_days,
    )