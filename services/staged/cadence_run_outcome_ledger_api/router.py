"""HTTP surface for the cadence run outcome ledger."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import cadence_run_outcomes

router = APIRouter(prefix="/api", tags=["cadence"])


class CadenceJobOutcome(BaseModel):
    job: str
    runs: int
    status_counts: dict[str, int]
    success_rate: float
    median_duration_s: float
    p95_duration_s: float
    null_rows_affected: int
    last_started_at: str | None


class CadenceRunOutcomeResponse(BaseModel):
    days: int
    jobs: list[CadenceJobOutcome]


@router.get(
    "/cadence/runs/outcomes",
    response_model=CadenceRunOutcomeResponse,
)
def get_cadence_run_outcomes(
    days: int = Query(default=7, ge=1),
    job: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> CadenceRunOutcomeResponse:
    result = cadence_run_outcomes(db, days=days, job=job)
    return CadenceRunOutcomeResponse(**result)