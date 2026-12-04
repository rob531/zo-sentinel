"""router.py -- HTTP surface for the registry_scan_lag_histogram service.

Thin wrapper that injects a real DB session via Depends(get_session) and
delegates the computation to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import scan_lag_histogram

router = APIRouter(prefix="/api", tags=["registry_scan_lag_histogram"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class LagHistogram(BaseModel):
    total: int
    buckets: list[BucketCount]
    by_source: dict[str, list[BucketCount]]


@router.get(
    "/registry/scan-lag-histogram",
    response_model=LagHistogram,
    summary="Histogram of server scan lag buckets",
)
def get_scan_lag_histogram(db: Session = Depends(get_session)) -> LagHistogram:
    """Return a quantised view of how long servers have gone unscanned."""
    raw = scan_lag_histogram(db)

    total = raw.get("total", 0)

    # Convert overall bucket dict to list of BucketCount
    buckets = [
        BucketCount(bucket=bucket, count=count)
        for bucket, count in raw.get("buckets", {}).items()
    ]

    # Convert per‑source bucket dicts similarly
    by_source_raw: dict[str, dict[str, int]] = raw.get("by_source", {})
    by_source = {
        source: [
            BucketCount(bucket=bucket, count=count)
            for bucket, count in bucket_dict.items()
        ]
        for source, bucket_dict in by_source_raw.items()
    }

    return LagHistogram(total=total, buckets=buckets, by_source=by_source)