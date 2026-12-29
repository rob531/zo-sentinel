"""HTTP surface for the registry scan-recency distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_scan_recency_distribution

router = APIRouter(prefix="/api", tags=["registry"])


class ScanRecencyBucket(BaseModel):
    bucket: str
    count: int
    server_ids_sample: list[str]


class ScanRecencyResponse(BaseModel):
    days: int
    source: str | None
    buckets: list[ScanRecencyBucket]
    total: int
    never_scanned: int
    median_days_ago: float | None
    generated_at: str


@router.get("/registry/scan-recency", response_model=ScanRecencyResponse)
def get_scan_recency(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=1, le=365),
    source: str | None = Query(default=None),
) -> ScanRecencyResponse:
    result = get_scan_recency_distribution(db, days=days, source=source)
    return ScanRecencyResponse(**result)