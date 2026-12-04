"""HTTP router for freshness surface computation-time reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import surface_compute_times

router = APIRouter(prefix="/api", tags=["freshness"])


class SurfaceComputeTime(BaseModel):
    surface: str
    compute_seconds: float
    computed_at: str
    payload_keys: list[str]
    payload_bytes: int


class SurfaceComputeTimesResponse(BaseModel):
    surfaces: list[SurfaceComputeTime]


@router.get(
    "/freshness/surface-compute-times",
    response_model=SurfaceComputeTimesResponse,
)
def get_surface_compute_times(
    db: Session = Depends(get_session),
) -> SurfaceComputeTimesResponse:
    result = surface_compute_times(db)
    return SurfaceComputeTimesResponse(**result)