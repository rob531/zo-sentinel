"""HTTP surface for the dispute workflow queue."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_dispute_queue

router = APIRouter(prefix="/api", tags=["dispute_workflow_queue"])


class DisputeQueueItem(BaseModel):
    id: int
    server_id: str
    server_name: str | None
    current_risk_tier: str | None
    submitted_by: str
    proposed_overall_risk: str | None
    reason_category: str | None
    status: str
    created_at: str
    resolved_at: str | None
    age_days: int


class DisputeQueueResponse(BaseModel):
    total: int
    by_status: dict[str, int]
    oldest_open_age_days: int
    items: list[DisputeQueueItem]


@router.get("/disputes/queue", response_model=DisputeQueueResponse)
def get_queue(
    db: Session = Depends(get_session),
    status: str | None = Query(default=None),
    limit: int = Query(default=50),
) -> DisputeQueueResponse:
    bounded_limit = max(1, min(limit, 200))
    payload = get_dispute_queue(db, status=status, limit=bounded_limit)
    return DisputeQueueResponse(**payload)