"""HTTP surface for perspective event creation recency."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import event_created_recency

router = APIRouter(
    prefix="/api/perspectives/events",
    tags=["perspective-events"],
)


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class DailyEventCount(BaseModel):
    date: str
    count: int


class EventCreatedRecencyResponse(BaseModel):
    days: int
    total_in_window: int
    by_change_type: list[ChangeTypeCount]
    by_day: list[DailyEventCount]


@router.get(
    "/created-recency",
    response_model=EventCreatedRecencyResponse,
)
def get_event_created_recency(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> EventCreatedRecencyResponse:
    result = event_created_recency(db, days)
    return EventCreatedRecencyResponse(
        days=days,
        total_in_window=result["total_in_window"],
        by_change_type=result["by_change_type"],
        by_day=result["by_day"],
    )