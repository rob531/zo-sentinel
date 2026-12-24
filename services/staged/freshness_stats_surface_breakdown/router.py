"""HTTP router for freshness statistics by surface."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import freshness_stats_surface_breakdown

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceStats(BaseModel):
    surface: str
    compute_seconds: float
    computed_at: datetime
    payload_key_count: int
    payload_keys: list[str]


class SurfaceStatsResponse(BaseModel):
    surfaces: list[SurfaceStats]
    total_surfaces: int


@router.get("/surfaces", response_model=SurfaceStatsResponse)
def get_surface_stats(
    db: Session = Depends(get_session),
) -> SurfaceStatsResponse:
    surfaces = freshness_stats_surface_breakdown(db)
    return SurfaceStatsResponse(
        surfaces=surfaces,
        total_surfaces=len(surfaces),
    )