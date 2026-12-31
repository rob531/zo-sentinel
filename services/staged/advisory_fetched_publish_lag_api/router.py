"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_fetched_publish_lag

router = APIRouter(prefix="/api", tags=["analysis"])


class FeedLag(BaseModel):
    feed: str
    severity: str | None = None
    advisories: int
    median_lag_seconds: float | None = None
    p90_lag_seconds: float | None = None
    min_lag_seconds: float | None = None
    max_lag_seconds: float | None = None
    stale_count: int
    unpublished_count: int


class AdvisoryFetchedPublishLagResponse(BaseModel):
    feeds: list[FeedLag]
    totals: dict[str, int]


@router.get(
    "/analysis/advisory-fetched-publish-lag",
    response_model=AdvisoryFetchedPublishLagResponse,
)
def get_advisory_fetched_publish_lag(
    db: Session = Depends(get_session),
    feed: str | None = None,
    max_lag_hours: float = 48,
) -> AdvisoryFetchedPublishLagResponse:
    result = advisory_fetched_publish_lag(
        db,
        feed=feed,
        max_lag_hours=max_lag_hours,
    )
    return AdvisoryFetchedPublishLagResponse.model_validate(result)