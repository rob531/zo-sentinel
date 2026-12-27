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

from .logic import get_observed_age_band_data

router = APIRouter(
    prefix="/api/registry-events",
    tags=["registry-events"],
)


class ObservedAgeBandCount(BaseModel):
    band: str
    count: int


class ObservedAgeBandResponse(BaseModel):
    bands: list[ObservedAgeBandCount]
    total: int
    registries: int
    newest_observed_at: datetime | None = None


@router.get("/observed-age-band", response_model=ObservedAgeBandResponse)
def get_observed_age_band(
    db: Session = Depends(get_session),
) -> ObservedAgeBandResponse:
    return ObservedAgeBandResponse(**get_observed_age_band_data(db))