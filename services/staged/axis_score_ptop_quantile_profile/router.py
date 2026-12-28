"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_score_ptop_quantile_profile

router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class AxisQuantileProfile(BaseModel):
    count: int
    min: float | None
    p25: float | None
    median: float | None
    p75: float | None
    max: float | None


@router.get(
    "/ptop-quantiles",
    response_model=dict[str, AxisQuantileProfile],
)
def get_ptop_quantiles(
    db: Session = Depends(get_session),
) -> dict[str, AxisQuantileProfile]:
    return axis_score_ptop_quantile_profile(db)