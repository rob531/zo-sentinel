"""HTTP surface for vulnerability advisory feed freshness reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import fetched_at_lag

router = APIRouter(
    prefix="/api/vuln/advisories",
    tags=["vuln-advisories"],
)


class FetchedLagBucket(BaseModel):
    bucket: str
    advisory_count: int
    avg_lag_hours: float


class FetchedLagResponse(BaseModel):
    feed: str | None
    days: int
    buckets: list[FetchedLagBucket]
    stale_count: int


@router.get("/fetched-lag", response_model=FetchedLagResponse)
def get_fetched_lag(
    feed: str | None = Query(default=None),
    days: int = Query(default=30),
    db: Session = Depends(get_session),
) -> FetchedLagResponse:
    days = max(1, min(365, days))
    result = fetched_at_lag(db, feed=feed, days=days)
    return FetchedLagResponse(**result)