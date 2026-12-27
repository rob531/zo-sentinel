"""HTTP surface for the cadence job throughput-rate API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import throughput_rate

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class JobThroughput(BaseModel):
    job: str
    runs: int
    total_rows: int
    rows_per_second: float
    median_seconds: float
    failure_count: int


class ThroughputRateResponse(BaseModel):
    jobs: list[JobThroughput]
    total_rows: int


@router.get("/throughput-rate", response_model=ThroughputRateResponse)
def get_throughput_rate(
    db: Session = Depends(get_session),
    job: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> ThroughputRateResponse:
    payload = throughput_rate(db, job=job, status=status)
    return ThroughputRateResponse.model_validate(payload)