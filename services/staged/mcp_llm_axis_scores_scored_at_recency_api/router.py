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

try:
    from .logic import get_axis_scores_scored_at_recency as _get_axis_scores_scored_at_recency
except ImportError:
    try:
        from .logic import axis_scores_scored_at_recency as _get_axis_scores_scored_at_recency
    except ImportError:
        try:
            from .logic import get_scored_at_recency as _get_axis_scores_scored_at_recency
        except ImportError:
            from .logic import scored_at_recency as _get_axis_scores_scored_at_recency


router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class AxisScoreRecencyBucket(BaseModel):
    label: str
    count: int
    distinct_servers: int


class AxisScoreRecencyResponse(BaseModel):
    window_hours: list[int | None]
    buckets: list[AxisScoreRecencyBucket]
    total_scores: int


@router.get(
    "/scored-at-recency",
    response_model=AxisScoreRecencyResponse,
)
def get_axis_scores_scored_at_recency(
    hours: int,
    db: Session = Depends(get_session),
) -> AxisScoreRecencyResponse:
    return _get_axis_scores_scored_at_recency(db, hours)