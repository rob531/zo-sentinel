"""HTTP surface for the analyst dispute queue status API."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_dispute_queue

router = APIRouter(prefix="/api", tags=["disputes"])


class StatusCount(BaseModel):
    status: str
    count: int
    oldest_created_at: datetime | None
    newest_created_at: datetime | None


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class DisputeQueueItem(BaseModel):
    id: int
    server_id: str
    name: str | None
    submitted_by: str
    proposed_overall_risk: float
    reason_category: str
    status: str
    created_at: datetime
    resolved_at: datetime | None


class DisputeQueueResponse(BaseModel):
    counts: list[StatusCount]
    by_reason_category: list[ReasonCategoryCount]
    open_total: int
    median_open_age_hours: float
    items: list[DisputeQueueItem]
    generated_at: datetime


@router.get("/disputes/queue", response_model=DisputeQueueResponse)
def read_dispute_queue(
    status: str | None = None,
    db: Session = Depends(get_session),
) -> DisputeQueueResponse:
    return DisputeQueueResponse(**get_dispute_queue(db, status=status))