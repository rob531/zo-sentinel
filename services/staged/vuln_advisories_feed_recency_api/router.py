from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import feed_recency

router = APIRouter(prefix="/api", tags=["vuln-advisories"])


class PublishedCount(BaseModel):
    date: str
    count: int


class FeedRecency(BaseModel):
    feed: str
    total: int
    published_last_N_days: list[PublishedCount] = Field(default_factory=list)
    latest_published_at: datetime | None = None
    latest_fetched_at: datetime | None = None
    freshness_lag_seconds: float | None = None


class FeedRecencyResponse(BaseModel):
    days: int
    generated_at: datetime
    feeds: list[FeedRecency] = Field(default_factory=list)


@router.get("/vuln-advisories/feed-recency", response_model=FeedRecencyResponse)
def get_feed_recency(
    db: Session = Depends(get_session),
    days: int = Query(30),
) -> FeedRecencyResponse:
    normalized_days = max(1, min(365, days))
    result: Any = feed_recency(db, normalized_days)

    generated_at = datetime.now(timezone.utc)
    if isinstance(result, dict):
        feeds = result.get("feeds", [])
        generated_at = result.get("generated_at") or generated_at
    else:
        feeds = result

    return FeedRecencyResponse(
        days=normalized_days,
        generated_at=generated_at,
        feeds=feeds,
    )