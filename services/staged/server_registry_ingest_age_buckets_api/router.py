"""HTTP surface for the server registry ingest-age buckets API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_ingest_age_buckets


router = APIRouter(prefix="/api", tags=["registry"])


class IngestAgeBucket(BaseModel):
    label: str
    min_days: int | None
    max_days: int | None
    servers: int
    tiers: dict[str, int]


class IngestAgeBucketsResponse(BaseModel):
    buckets: list[IngestAgeBucket]
    median_age_days: float | None
    mean_age_days: float | None
    total_servers: int
    generated_at: str


@router.get(
    "/registry/ingest-age-buckets",
    response_model=IngestAgeBucketsResponse,
)
def get_registry_ingest_age_buckets(
    bucket_days: str = "30,90,180,365",
    registry_source: str | None = None,
    db: Session = Depends(get_session),
) -> IngestAgeBucketsResponse:
    result = get_ingest_age_buckets(
        db,
        bucket_days=bucket_days,
        registry_source=registry_source,
    )
    return IngestAgeBucketsResponse(**result)