from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_feed_profile

router = APIRouter(prefix="/api", tags=["advisory"])


class FeedProfileEntry(BaseModel):
    feed: str
    count: int
    avg_severity: float | None
    latest_published_at: str | None
    distinct_packages: int


class FeedProfileResponse(BaseModel):
    days: int
    total: int
    feeds: list[FeedProfileEntry]


@router.get("/advisory/feed-profile", response_model=FeedProfileResponse)
def get_feed_profile(
    days: int = Query(default=30),
    db: Session = Depends(get_session),
) -> FeedProfileResponse:
    days = max(1, min(days, 365))
    return FeedProfileResponse(**compute_feed_profile(db, days=days))