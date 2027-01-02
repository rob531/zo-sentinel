"""HTTP surface for vulnerability advisory publish-age buckets."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

try:
    from .logic import advisory_publish_age_buckets
except ImportError:
    from .logic import publish_age_buckets as advisory_publish_age_buckets

router = APIRouter(prefix="/api", tags=["vuln-advisory"])


class AgeBucket(BaseModel):
    band: str
    count: int


class FeedCount(BaseModel):
    feed: str
    count: int


class PublishAgeBucketsResponse(BaseModel):
    total: int
    bands: list[AgeBucket]
    by_feed: list[FeedCount]
    newest_published_at: str | None = None


@router.get(
    "/vuln/advisory-publish-age-buckets",
    response_model=PublishAgeBucketsResponse,
)
def get_advisory_publish_age_buckets(
    feed: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> PublishAgeBucketsResponse:
    result = advisory_publish_age_buckets(db, feed=feed)
    return PublishAgeBucketsResponse.model_validate(result)