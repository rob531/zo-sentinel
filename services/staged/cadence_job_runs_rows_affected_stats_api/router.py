"""HTTP surface for cadence job run rows-affected statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_rows_affected_stats as _get_rows_affected_stats

router = APIRouter(prefix="/api", tags=["cadence"])


class JobRowsAffectedStats(BaseModel):
    job: str
    runs: int
    successes: int
    failures: int
    total_rows_affected: int
    mean_rows_affected: float | None
    mean_duration_seconds: float | None


class RowsAffectedStatsResponse(BaseModel):
    jobs: list[JobRowsAffectedStats]
    total_runs: int
    generated_at: str


@router.get(
    "/cadence/runs-rows-affected-stats",
    response_model=RowsAffectedStatsResponse,
)
def get_cadence_rows_affected_stats(
    days: int | None = None,
    db: Session = Depends(get_session),
) -> RowsAffectedStatsResponse:
    return _get_rows_affected_stats(db, days=days)