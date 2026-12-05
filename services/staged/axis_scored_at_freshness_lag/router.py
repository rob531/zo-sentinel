"""router.py -- HTTP surface for axis_scored_at_freshness_lag service.

Thin wrapper that injects a real SQLAlchemy Session via Depends(get_session)
and delegates the business logic to .logic.rollup_axis_freshness_lag.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rollup_axis_freshness_lag

router = APIRouter(prefix="/api", tags=["scores"])


class AxisInfo(BaseModel):
    axis_name: str
    latest_scored_at: Optional[str] = None
    lag_hours: Optional[float] = None
    stale_servers: int
    total_servers: int


class FreshnessResponse(BaseModel):
    days: int
    axes: List[AxisInfo]


@router.get(
    "/scores/axis-freshness-lag",
    response_model=FreshnessResponse,
    summary="Report freshness lag per risk axis",
)
def get_axis_freshness_lag(
    days: int = Query(14, ge=1),
    db: Session = Depends(get_session),
) -> FreshnessResponse:
    """
    Return a JSON payload describing how stale the LLM axis scoring rows are
    for each risk axis.

    Parameters
    ----------
    days: int
        Number of days to look back when filtering scores (default 14).
    db: Session
        SQLAlchemy session injected by FastAPI.

    Returns
    -------
    FreshnessResponse
        Structured response containing the lag information per axis.
    """
    result = rollup_axis_freshness_lag(db, days=days)
    return FreshnessResponse(**result)