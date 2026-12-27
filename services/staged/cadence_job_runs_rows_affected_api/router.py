"""HTTP surface for cadence job run rows-affected rollups."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun

from .logic import rows_affected_rollup

router = APIRouter(prefix="/api/cadence/jobs", tags=["cadence"])


class JobRowsAffected(BaseModel):
    job: str
    runs: int
    succeeded: int
    failed: int
    rows_affected_total: int
    rows_affected_avg: float
    last_finished_at: str | None


class RowsAffectedResponse(BaseModel):
    days: int
    jobs: list[JobRowsAffected]


@router.get("/rows-affected", response_model=RowsAffectedResponse)
def get_rows_affected(
    job: str | None = None,
    days: int = 30,
    db: Session = Depends(get_session),
) -> RowsAffectedResponse:
    rollups = rows_affected_rollup(db, job, days)
    return RowsAffectedResponse(days=days, jobs=rollups)