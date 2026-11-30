"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_cadence_job_detail_shape

router = APIRouter(prefix="/api", tags=["cadence_job_detail_shape"])


class StatusCount(BaseModel):
    status: str
    count: int


class DetailKeyCount(BaseModel):
    key: str
    count: int


class JobDetail(BaseModel):
    job: str
    runs: int
    statuses: list[StatusCount]
    avg_duration_seconds: float | None = Field(default=None)
    total_rows_affected: int | None = Field(default=None)
    max_rows_affected: int | None = Field(default=None)
    detail_keys: list[DetailKeyCount]


class Totals(BaseModel):
    runs: int
    jobs: int


class CadenceJobDetailShapeResponse(BaseModel):
    jobs: list[JobDetail]
    totals: Totals


@router.get(
    "/cadence/job-detail-shape",
    response_model=CadenceJobDetailShapeResponse,
    summary="Aggregated shape of cadence job runs",
)
def get_job_detail_shape(db: Session = Depends(get_session)) -> CadenceJobDetailShapeResponse:
    """Delegate to the service logic to compute the shape summary."""
    result = get_cadence_job_detail_shape(db)
    return CadenceJobDetailShapeResponse(**result)