"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import volume_by_source

router = APIRouter(prefix="/api", tags=["axis_score_volume_by_source"])


class AxisInfo(BaseModel):
    axis_name: str
    rows: int
    servers: int


class SourceInfo(BaseModel):
    registry_source: Optional[str]
    rows: int
    servers: int
    axes: List[AxisInfo]
    first_scored_at: Optional[datetime]
    last_scored_at: Optional[datetime]


class VolumeResponse(BaseModel):
    generated_at: datetime
    total_rows: int
    sources: List[SourceInfo]


@router.get("/scoring/volume-by-source", response_model=VolumeResponse)
def get_volume_by_source(db: Session = Depends(get_session)) -> VolumeResponse:
    """Return aggregated LLM axis‑score volume per registry source."""
    data = volume_by_source(db)
    return VolumeResponse(**data)