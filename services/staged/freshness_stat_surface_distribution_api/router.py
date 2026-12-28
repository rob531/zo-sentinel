"""HTTP surface for freshness-stat surface distribution reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_surface_distribution

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceDistributionEntry(BaseModel):
    surface: str
    row_count: int
    last_computed_at: str | None
    compute_seconds_avg: float | None
    compute_seconds_max: float | None


class SurfaceDistributionResponse(BaseModel):
    days: int
    surfaces: list[SurfaceDistributionEntry]


@router.get("/surface-distribution", response_model=SurfaceDistributionResponse)
def get_surface_distribution(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> SurfaceDistributionResponse:
    result = compute_surface_distribution(db, days)
    return SurfaceDistributionResponse(**result)