"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import feed_freshness_mix

router = APIRouter(prefix="/api", tags=["advisory_feed_freshness_mix"])


class FeedInfo(BaseModel):
    feed: str
    advisory_count: int
    advisories_7d: int
    advisories_30d: int
    newest_published_at: str | None
    oldest_published_at: str | None
    median_age_days: float | None
    feeds_missing_published_at: int


class FeedFreshnessResponse(BaseModel):
    feeds: list[FeedInfo]
    generated_at: str


@router.get("/advisories/feed-freshness", response_model=FeedFreshnessResponse)
def get_feed_freshness(db: Session = Depends(get_session)) -> FeedFreshnessResponse:
    """Return per‑feed advisory freshness statistics."""
    result = feed_freshness_mix(db)
    # Ensure generated_at is an ISO‑8601 string
    if isinstance(result.get("generated_at"), datetime):
        result["generated_at"] = result["generated_at"].isoformat()
    return FeedFreshnessResponse(**result)