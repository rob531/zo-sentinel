"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to logic.compute_axis_drivers.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import List, Literal

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import compute_axis_drivers

router = APIRouter(prefix="/api/scoring", tags=["overall_risk_axis_top_drivers"])

_ALLOWED_AXES = [
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
]


class CohortCounts(BaseModel):
    high: int = Field(..., description="Number of servers in the high‑risk cohort")
    low: int = Field(..., description="Number of servers in the low‑risk cohort")


class Driver(BaseModel):
    axis: str = Field(..., description="Axis name")
    high_mean_p_top: float = Field(..., description="Mean p_top for high cohort")
    low_mean_p_top: float = Field(..., description="Mean p_top for low cohort")
    delta: float = Field(..., description="high_mean_p_top - low_mean_p_top")
    high_count: int = Field(..., description="Number of high‑cohort servers contributing")


class AxisDriversResponse(BaseModel):
    limit: int = Field(..., description="Requested limit")
    cohorts: CohortCounts
    drivers: List[Driver]


@router.get(
    "/axis-top-drivers",
    response_model=AxisDriversResponse,
    summary="Top drivers of overall risk",
)
def get_axis_top_drivers(
    limit: int = Query(20, ge=1, description="Maximum number of drivers to return"),
    db: Session = Depends(get_session),
) -> AxisDriversResponse:
    """
    Retrieve the top axis drivers that differentiate high‑risk from low‑risk servers.
    """
    # Pull the latest score per server per axis.
    subq = (
        db.query(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.p_top,
            McpServerRegistry.risk_tier,
            McpLlmAxisScore.scored_at,
        )
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .filter(McpLlmAxisScore.axis_name.in_(_ALLOWED_AXES))
        .order_by(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.scored_at.desc(),
        )
        .all()
    )

    # Deduplicate to keep only the latest row per (server, axis).
    latest_rows: dict[tuple[int, str], dict] = {}
    for (
        server_id,
        axis_name,
        label,
        p_top,
        risk_tier,
        scored_at,
    ) in subq:
        key = (server_id, axis_name)
        if key not in latest_rows:
            latest_rows[key] = {
                "server_id": server_id,
                "axis_name": axis_name,
                "label": label,
                "p_top": float(p_top) if p_top is not None else 0.0,
                "risk_tier": risk_tier,
            }

    rows = list(latest_rows.values())
    result = compute_axis_drivers(rows, limit)

    return AxisDriversResponse(**result)


@router.get(
    "/axis-top-drivers/health",
    summary="Health check for the axis‑top‑drivers endpoint",
)
def health() -> dict[Literal["status"], Literal["ok"]]:
    """Simple health probe."""
    return {"status": "ok"}