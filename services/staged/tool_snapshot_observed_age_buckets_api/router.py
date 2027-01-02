"""HTTP surface for observed-age bucket analytics."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import observed_age_buckets

router = APIRouter(prefix="/api", tags=["tool-snapshot-observed-age-buckets"])


class AgeBucket(BaseModel):
    bucket: str
    count: int
    servers: int


class ObservedAgeBucketsResponse(BaseModel):
    buckets: list[AgeBucket]
    total: int
    generated_at: str


@router.get("/tools/observed-age-buckets", response_model=ObservedAgeBucketsResponse)
def get_observed_age_buckets(
    db: Session = Depends(get_session),
) -> ObservedAgeBucketsResponse:
    result = observed_age_buckets(db)

    if isinstance(result, dict):
        buckets = result.get("buckets", [])
        total = int(result.get("total", sum(item["count"] for item in buckets)))
        generated_at = result.get("generated_at")
    else:
        buckets = result
        total = sum(item["count"] for item in buckets)
        generated_at = None

    return ObservedAgeBucketsResponse(
        buckets=buckets,
        total=total,
        generated_at=generated_at or datetime.now(timezone.utc).isoformat(),
    )