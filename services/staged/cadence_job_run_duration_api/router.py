"""HTTP surface for cadence job-run duration statistics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import job_run_duration_stats

router = APIRouter(
    prefix="/api/cadence/job-run",
    tags=["cadence-job-run"],
)


class JobRunDurationStats(BaseModel):
    job: str
    total: int
    completed: int
    incomplete: int
    min_seconds: float | None
    median_seconds: float | None
    max_seconds: float | None
    mean_seconds: float | None
    rows_affected_total: int


class JobRunDurationResponse(BaseModel):
    jobs: list[JobRunDurationStats]
    generated_at: datetime


@router.get("/duration", response_model=JobRunDurationResponse)
def get_job_run_duration(
    db: Session = Depends(get_session),
) -> JobRunDurationResponse:
    return JobRunDurationResponse(**job_run_duration_stats(db))