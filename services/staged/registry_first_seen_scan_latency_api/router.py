"""HTTP surface for registry first-seen to scan latency reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import calculate_scan_latency

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class ScanLatencyBucket(BaseModel):
    bucket: str
    count: int


class RegistrySourceScanLatency(BaseModel):
    registry_source: str
    count: int
    never_scanned: int


class ScanLatencyResponse(BaseModel):
    days: int
    generated_at: str
    total_servers: int
    never_scanned: int
    median_hours_to_scan: float | None
    buckets: list[ScanLatencyBucket]
    by_source: list[RegistrySourceScanLatency]


@router.get("/scan-latency", response_model=ScanLatencyResponse)
def get_scan_latency(
    days: int = Query(default=90),
    db: Session = Depends(get_session),
) -> ScanLatencyResponse:
    result = calculate_scan_latency(db, days)
    return ScanLatencyResponse(**result)