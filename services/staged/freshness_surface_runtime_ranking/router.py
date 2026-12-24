"""HTTP surface for freshness surface runtime ranking."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import surface_runtime_ranking

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceRuntimeRankingItem(BaseModel):
    surface: str
    compute_seconds: float
    computed_at: datetime | str
    age_seconds: int
    stale: bool
    payload_keys: list[str] = Field(default_factory=list)


class SurfaceRuntimeRankingResponse(BaseModel):
    surfaces: list[SurfaceRuntimeRankingItem]
    count: int


@router.get(
    "/surface-runtime-ranking",
    response_model=SurfaceRuntimeRankingResponse,
)
def get_surface_runtime_ranking(
    limit: int = Query(default=20),
    db: Session = Depends(get_session),
) -> SurfaceRuntimeRankingResponse:
    bounded_limit = max(1, min(100, limit))
    result = surface_runtime_ranking(db, bounded_limit)

    if isinstance(result, dict):
        surfaces = result.get("surfaces", [])
        count = result.get("count", len(surfaces))
    elif isinstance(result, tuple):
        surfaces, count = result
    else:
        surfaces = result
        count = len(surfaces)

    return SurfaceRuntimeRankingResponse(surfaces=surfaces, count=count)