from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_coverage

router = APIRouter(prefix="/api", tags=["scoring"])


class MissingAxisHistogramEntry(BaseModel):
    axis_name: str
    server_count: int


class AxisCoverageResponse(BaseModel):
    complete: int
    partial: int
    unassayed: int
    total_servers: int
    coverage_pct: float
    missing_axis_histogram: list[MissingAxisHistogramEntry]


@router.get("/scoring/axis-coverage", response_model=AxisCoverageResponse)
def get_axis_coverage(db: Session = Depends(get_session)) -> AxisCoverageResponse:
    result = axis_coverage(db)
    return AxisCoverageResponse(**result)