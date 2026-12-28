"""HTTP surface for cadence rows-affected distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rows_affected_distribution

router = APIRouter(
    prefix="/api/cadence",
    tags=["cadence"],
)


class RowsAffectedBand(BaseModel):
    band: str
    lower: int
    upper: int | None
    count: int


class RowsAffectedDistributionResponse(BaseModel):
    total_runs: int
    banded: int
    bands: list[RowsAffectedBand]
    max_rows_affected: int | None


@router.get(
    "/rows-affected-distribution",
    response_model=RowsAffectedDistributionResponse,
)
def get_rows_affected_distribution(
    db: Session = Depends(get_session),
) -> RowsAffectedDistributionResponse:
    return RowsAffectedDistributionResponse(**rows_affected_distribution(db))