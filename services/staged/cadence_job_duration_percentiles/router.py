"""HTTP surface for cadence job duration percentiles."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import duration_percentiles

router = APIRouter(prefix="/api/cadence/jobs", tags=["cadence"])


class JobDurationPercentiles(BaseModel):
    job: str
    runs: int
    p50_seconds: float
    p90_seconds: float
    p99_seconds: float
    max_seconds: float
    mean_rows_affected: float


class DurationPercentilesResponse(BaseModel):
    days: int
    jobs: list[JobDurationPercentiles]


@router.get("/duration-percentiles", response_model=DurationPercentilesResponse)
def get_duration_percentiles(
    days: int = 30,
    db: Session = Depends(get_session),
) -> DurationPercentilesResponse:
    result = duration_percentiles(db, days)
    return DurationPercentilesResponse(
        days=result.get("days", days),
        jobs=result["jobs"],
    )