"""HTTP surface for cadence job status reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import cadence_job_status_matrix

router = APIRouter(prefix="/api/cadence/jobs", tags=["cadence"])


class StatusCount(BaseModel):
    status: str
    count: int


class JobStatus(BaseModel):
    job: str
    runs: int
    by_status: list[StatusCount]
    rows_affected_total: int
    rows_affected_avg: float
    last_started_at: str
    avg_duration_seconds: float


class StatusMatrixResponse(BaseModel):
    total_runs: int
    jobs: list[JobStatus]


@router.get("/status-matrix", response_model=StatusMatrixResponse)
def get_status_matrix(db: Session = Depends(get_session)) -> StatusMatrixResponse:
    return StatusMatrixResponse(**cadence_job_status_matrix(db))