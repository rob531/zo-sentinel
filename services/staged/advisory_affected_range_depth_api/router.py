"""HTTP surface for advisory affected-range depth reporting."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_affected_range_depth

router = APIRouter(
    prefix="/api/advisories",
    tags=["advisory_affected_range_depth_api"],
)


class AffectedRangeBucket(BaseModel):
    bucket: str
    advisories: int
    distinct_feeds: int


class AdvisoryFeedCount(BaseModel):
    feed: str
    advisories: int


class AffectedRangeDepthResponse(BaseModel):
    total: int
    buckets: list[AffectedRangeBucket]
    feeds: list[AdvisoryFeedCount]
    max_ranges: int


@router.get("/affected-range-depth", response_model=AffectedRangeDepthResponse)
def read_affected_range_depth(
    feed: str | None = None,
    ecosystem: str | None = None,
    db: Session = Depends(get_session),
) -> AffectedRangeDepthResponse:
    return get_affected_range_depth(
        db,
        feed=feed,
        ecosystem=ecosystem,
    )