"""router.py -- the service's HTTP surface (one concern, one file).

Thin router that injects the real Session via Depends(get_session) and
delegates to the service's logic module.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# Import the service's core logic (relative import for promotion compatibility)
from .logic import cadence_job_outcome_mix

router = APIRouter(prefix="/api", tags=["cadence_job_outcome_mix"])


class JobOutcome(BaseModel):
    job: str
    runs: int
    status_counts: Dict[str, int] = Field(default_factory=dict)
    rows_affected: int
    avg_duration_seconds: Optional[float] = None


class OutcomeResponse(BaseModel):
    days: int
    jobs: List[JobOutcome] = Field(default_factory=list)


@router.get(
    "/cadence/jobs/outcomes",
    response_model=OutcomeResponse,
    summary="Roll up cadence job outcomes over the past N days",
)
def get_cadence_job_outcomes(
    days: int = Query(7, ge=1, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> OutcomeResponse:
    """
    Return a per‑job roll‑up of cadence job runs for the last *days* days.
    The heavy lifting is performed in :pyfunc:`services.staged.cadence_job_outcome_mix.logic.cadence_job_outcome_mix`.
    """
    result = cadence_job_outcome_mix(db, days)
    return OutcomeResponse(**result)