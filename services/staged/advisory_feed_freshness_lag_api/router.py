"""HTTP surface for advisory feed freshness lag statistics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory  # noqa: F401

from .logic import compute_feed_lag

router = APIRouter(prefix="/api", tags=["advisories"])


class FeedLagEntry(BaseModel):
    feed: str
    advisory_count: int
    median_lag_hours: float
    p90_lag_hours: float
    oldest_fetched_at: str


class FeedLagResponse(BaseModel):
    generated_at: str
    feeds: list[FeedLagEntry]


@router.get("/advisories/feed-lag", response_model=FeedLagResponse)
def get_advisory_feed_lag(
    db: Session = Depends(get_session),
) -> FeedLagResponse:
    result: Any = compute_feed_lag(db)
    if isinstance(result, dict):
        feeds = result.get("feeds", [])
        generated_at = result.get("generated_at")
    else:
        feeds = result
        generated_at = None

    return FeedLagResponse(
        generated_at=generated_at
        or datetime.now(timezone.utc).isoformat(),
        feeds=[FeedLagEntry.model_validate(feed) for feed in feeds],
    )