from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import freshness_surface_seconds_leaderboard

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class ComputeLeaderboardRow(BaseModel):
    surface: str
    compute_seconds: float
    computed_at: str
    payload_keys: list[str]
    payload_bytes: int
    age_seconds: int


class ComputeLeaderboardResponse(BaseModel):
    rows: list[ComputeLeaderboardRow]
    total_surfaces: int
    slowest_surface: str | None
    median_compute_seconds: float | None


@router.get("/compute-leaderboard", response_model=ComputeLeaderboardResponse)
def get_compute_leaderboard(
    db: Session = Depends(get_session),
    limit: int = Query(default=25, ge=1),
) -> ComputeLeaderboardResponse:
    return ComputeLeaderboardResponse(
        **freshness_surface_seconds_leaderboard(db, limit=limit)
    )