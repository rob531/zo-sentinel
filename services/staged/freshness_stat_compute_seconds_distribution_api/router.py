"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import freshness_stat_compute_seconds_distribution

router = APIRouter(
    prefix="/api/freshness",
    tags=["freshness"],
)


class FreshnessSurfaceStats(BaseModel):
    surface: str
    row_count: int
    latest_compute_seconds: float | None
    mean_compute_seconds: float | None
    median_compute_seconds: float | None
    newest_computed_at: datetime | None
    age_seconds: float | None


class FreshnessComputeSecondsResponse(BaseModel):
    generated_at: datetime
    surfaces: list[FreshnessSurfaceStats]
    slowest_surface: str | None


@router.get(
    "/compute-seconds",
    response_model=FreshnessComputeSecondsResponse,
)
def get_freshness_compute_seconds(
    surface: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> Any:
    return freshness_stat_compute_seconds_distribution(db, surface=surface)