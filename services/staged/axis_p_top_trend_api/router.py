"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_axis_p_top_trend

router = APIRouter(prefix="/api", tags=["axis-p-top-trend"])

KNOWN_AXES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


class AxisTrendResponse(BaseModel):
    axis: str
    days: int
    series: list[dict]


@router.get("/axes/p-top-trend", response_model=AxisTrendResponse)
def get_p_top_trend(
    axis_name: str | None = Query(default=None),
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> AxisTrendResponse:
    if not axis_name:
        raise HTTPException(status_code=400, detail={"error": "axis_name is required"})
    if axis_name not in KNOWN_AXES:
        raise HTTPException(
            status_code=400,
            detail={"error": f"axis_name must be one of: {', '.join(sorted(KNOWN_AXES))}"},
        )

    payload = get_axis_p_top_trend(db, axis_name=axis_name, days=days)
    return AxisTrendResponse(**payload)