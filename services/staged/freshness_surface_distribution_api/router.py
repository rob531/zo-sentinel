"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import surface_distribution

router = APIRouter(prefix="/api/freshness", tags=["freshness"])


class SurfaceDistributionRow(BaseModel):
    surface: str
    computed_at: datetime
    compute_seconds: float
    payload_key_count: int
    payload_size_bytes: int


class SurfaceDistributionResponse(BaseModel):
    surfaces: list[SurfaceDistributionRow]


@router.get("/surfaces", response_model=SurfaceDistributionResponse)
def get_surfaces(db: Session = Depends(get_session)) -> SurfaceDistributionResponse:
    return SurfaceDistributionResponse(surfaces=surface_distribution(db))