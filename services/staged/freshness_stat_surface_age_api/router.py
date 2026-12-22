"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_surface_age_stats

router = APIRouter(prefix="/api", tags=["freshness"])


class SurfaceInfo(BaseModel):
    surface: str
    age_seconds: float
    compute_seconds: int
    payload_len: int
    payload_missing: bool


class SummaryInfo(BaseModel):
    surface_count: int
    stale_surfaces: int
    worst_surface: str
    worst_age_seconds: float


class FreshnessResponse(BaseModel):
    surfaces: List[SurfaceInfo]
    summary: SummaryInfo


@router.get("/freshness/surface-age", response_model=FreshnessResponse)
def freshness_surface_age(db: Session = Depends(get_session)) -> FreshnessResponse:
    """Return per‑surface freshness ages and a global summary."""
    result = get_surface_age_stats(db)
    return FreshnessResponse(**result)