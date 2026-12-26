"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting. Thin: injects the real Session via
Depends(get_session), delegates to logic.py, and returns typed response data.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rows_affected_band

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class BandCountResponse(BaseModel):
    band: str
    count: int


class JobRowsAffectedBandResponse(BaseModel):
    job: str
    total_runs: int
    bands: list[BandCountResponse]
    avg_duration_seconds: float


class RowsAffectedBandResponse(BaseModel):
    jobs: list[JobRowsAffectedBandResponse]


@router.get(
    "/rows-affected-band",
    response_model=RowsAffectedBandResponse,
)
def get_rows_affected_band(
    db: Session = Depends(get_session),
) -> RowsAffectedBandResponse:
    result = rows_affected_band(db)
    return RowsAffectedBandResponse(**result)