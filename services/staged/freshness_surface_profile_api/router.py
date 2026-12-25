"""HTTP surface for freshness surface-profile reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import FreshnessStat

from .logic import freshness_surface_profile

router = APIRouter(
    prefix="/api/freshness",
    tags=["freshness"],
)


class SurfaceProfile(BaseModel):
    surface: str
    last_computed_at: datetime
    age_seconds: float
    compute_seconds: float | None
    payload_keys: list[str]


class SurfaceProfileResponse(BaseModel):
    total_surfaces: int
    stale_surfaces: int
    surfaces: list[SurfaceProfile]


@router.get("/surface-profile", response_model=SurfaceProfileResponse)
def get_surface_profile(
    stale_after_seconds: float = Query(default=3600, ge=0),
    db: Session = Depends(get_session),
) -> SurfaceProfileResponse:
    result = freshness_surface_profile(db, stale_after_seconds)
    return SurfaceProfileResponse(**result)