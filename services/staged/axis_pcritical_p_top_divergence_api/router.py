"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the analysis API, injects the real database session,
and delegates axis divergence aggregation to the service logic.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import axis_pcritical_p_top_divergence

router = APIRouter(prefix="/api/analysis", tags=["analysis"])


class TopServerDivergence(BaseModel):
    server_id: str
    gap: float


class AxisCriticalDivergence(BaseModel):
    axis_name: str
    rows: int
    avg_p_top: float
    avg_p_critical: float
    avg_gap: float
    critical_dominant: bool
    critical_majority_count: int
    top_servers: list[TopServerDivergence]


class AxisCriticalDivergenceResponse(BaseModel):
    axes: list[AxisCriticalDivergence]
    generated_at: datetime


@router.get(
    "/axis-critical-divergence",
    response_model=AxisCriticalDivergenceResponse,
)
def get_axis_critical_divergence(
    db: Session = Depends(get_session),
) -> AxisCriticalDivergenceResponse:
    result: Any = axis_pcritical_p_top_divergence(db)

    if isinstance(result, dict):
        axes = result.get("axes", [])
        generated_at = result.get("generated_at") or datetime.now(timezone.utc)
    else:
        axes = result
        generated_at = datetime.now(timezone.utc)

    return AxisCriticalDivergenceResponse(
        axes=axes,
        generated_at=generated_at,
    )