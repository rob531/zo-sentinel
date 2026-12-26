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

from .logic import updated_at_freshness_histogram

router = APIRouter(
    prefix="/api/server-identity",
    tags=["server-identity"],
)


class FreshnessBucket(BaseModel):
    bucket: str
    count: int


class UpdatedAtFreshnessResponse(BaseModel):
    total: int
    buckets: list[FreshnessBucket]
    stale_count: int


@router.get(
    "/updated-at-freshness",
    response_model=UpdatedAtFreshnessResponse,
)
def get_updated_at_freshness(
    db: Session = Depends(get_session),
) -> UpdatedAtFreshnessResponse:
    histogram = updated_at_freshness_histogram(db)
    bucket_order = ("1h", "24h", "7d", "30d", "older", "null")
    buckets = [
        FreshnessBucket(bucket=bucket, count=int(histogram.get(bucket, 0)))
        for bucket in bucket_order
    ]
    stale_count = sum(
        int(histogram.get(bucket, 0))
        for bucket in ("7d", "30d", "older")
    )
    return UpdatedAtFreshnessResponse(
        total=sum(item.count for item in buckets),
        buckets=buckets,
        stale_count=stale_count,
    )