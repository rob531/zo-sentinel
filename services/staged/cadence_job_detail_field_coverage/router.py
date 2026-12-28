"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import detail_field_coverage

router = APIRouter(prefix="/api", tags=["cadence-job-detail-field-coverage"])


class DetailKeyCoverage(BaseModel):
    key: str
    count: int
    pct: float


class DurationBucket(BaseModel):
    bucket: str
    count: int


class JobDetailCoverage(BaseModel):
    job: str
    runs: int
    detail_null: int
    detail_empty: int
    detail_populated: int
    detail_keys: list[DetailKeyCoverage]
    duration_buckets: list[DurationBucket]


class DetailFieldCoverageResponse(BaseModel):
    generated_at: str
    jobs: list[JobDetailCoverage]


@router.get(
    "/cadence/detail-coverage",
    response_model=DetailFieldCoverageResponse,
)
def get_detail_field_coverage(
    job: str | None = None,
    db: Session = Depends(get_session),
) -> DetailFieldCoverageResponse:
    report = detail_field_coverage(db, job=job)
    if isinstance(report, dict):
        return DetailFieldCoverageResponse(**report)
    return DetailFieldCoverageResponse(jobs=list(report))