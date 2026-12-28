"""HTTP surface for dispute ageing and backlog analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_dispute_ageing

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class AgeingBucket(BaseModel):
    bucket: str
    count: int


class DisputeAgeingResponse(BaseModel):
    days: int
    open_total: int
    resolved_total: int
    buckets: list[AgeingBucket]
    by_status: dict[str, int]
    oldest_open_days: int


@router.get("/ageing", response_model=DisputeAgeingResponse)
def dispute_ageing(
    days: int = Query(90, ge=0),
    db: Session = Depends(get_session),
) -> DisputeAgeingResponse:
    result = get_dispute_ageing(db, days)
    return DisputeAgeingResponse(**result)