"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_feed_freshness_lag

router = APIRouter(prefix="/api", tags=["advisory_feed_freshness_lag"])


class FeedInfo(BaseModel):
    feed: str
    advisory_count: int
    recent_count: int
    last_published_at: datetime
    last_fetched_at: datetime
    lag_hours: float
    freshness_state: str = Field(..., description="fresh (<24h), stale (<72h), lagging (>=72h)")


class FeedFreshnessResponse(BaseModel):
    feeds: List[FeedInfo]
    feeds_count: int
    generated_at: datetime


@router.get("/vuln/feed-freshness-lag", response_model=FeedFreshnessResponse)
def get_feed_freshness(db: Session = Depends(get_session)) -> FeedFreshnessResponse:
    data = get_feed_freshness_lag(db)
    return FeedFreshnessResponse(**data)