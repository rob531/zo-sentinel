"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import job_start_hour_histogram

router = APIRouter(
    prefix="/api/cadence",
    tags=["cadence_job_start_hour_histogram"],
)


class HourBucket(BaseModel):
    hour: int
    count: int


class JobStatusCount(BaseModel):
    job: str
    status: str
    count: int


class JobStartHourHistogramResponse(BaseModel):
    days: int
    hours: list[HourBucket]
    jobs: list[JobStatusCount]


@router.get(
    "/job-start-hour-histogram",
    response_model=JobStartHourHistogramResponse,
)
def get_job_start_hour_histogram(
    days: int = Query(default=7, ge=1),
    db: Session = Depends(get_session),
) -> JobStartHourHistogramResponse:
    return job_start_hour_histogram(db, days)