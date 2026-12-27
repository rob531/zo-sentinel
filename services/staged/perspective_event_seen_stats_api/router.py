"""router.py -- the service's HTTP surface for perspective event-seen statistics.

Exposes ``router`` for service registration and delegates all data access to
``logic.py`` through the application's SQLAlchemy session.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import event_seen_stats

router = APIRouter(
    prefix="/api",
    tags=["perspectives"],
)


class ChangeTypeStats(BaseModel):
    change_type: Optional[str]
    total_events: int
    seen_events: int
    unseen_events: int
    distinct_servers: int
    top_new_tier: Optional[str]


class EventSeenStatsResponse(BaseModel):
    change_types: list[ChangeTypeStats]
    perspectives_with_events: int
    total_unseen: int
    generated_at: datetime


@router.get(
    "/perspectives/event-seen-stats",
    response_model=EventSeenStatsResponse,
)
def get_event_seen_stats(
    days: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_session),
) -> EventSeenStatsResponse:
    return event_seen_stats(db, days=days)