"""router.py -- the service's HTTP surface (one concern, one file).

Thin wrapper that injects the real Session via Depends(get_session) and
delegates to the service's logic module. Relative imports keep the module
usable both in the staged and active package layouts.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tier_rollup

router = APIRouter(prefix="/api", tags=["freshness_stats_tier_rollup"])


class SurfaceStat(BaseModel):
    surface: str
    row_count: int
    computed_at: str = Field(..., description="ISO‑8601 timestamp")
    compute_seconds_max: float
    compute_seconds_mean: float
    tier_mix: dict[str, int]


class Totals(BaseModel):
    surfaces: int
    rows: int


class FreshnessTierRollupResponse(BaseModel):
    surfaces: list[SurfaceStat]
    totals: Totals
    generated_at: str = Field(..., description="ISO‑8601 timestamp")


@router.get(
    "/freshness/tier-rollup",
    response_model=FreshnessTierRollupResponse,
    summary="Per‑surface freshness rollup with risk‑tier mix",
)
def get_freshness_tier_rollup(
    surface: Optional[str] = Query(
        default=None,
        description="If provided, limits the rollup to the specified surface",
    ),
    db: Session = Depends(get_session),
) -> FreshnessTierRollupResponse:
    """
    Return a rollup of freshness statistics per surface, optionally filtered
    by a single surface name.
    """
    result = tier_rollup(db, surface)
    return FreshnessTierRollupResponse(**result)