"""HTTP surface for the axis name distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .contract import AxisNameDistributionResponse
from .logic import compute_axis_name_distribution

router = APIRouter(prefix="/api", tags=["axis-name-distribution"])


@router.get(
    "/axis/name-distribution",
    response_model=AxisNameDistributionResponse,
)
def get_axis_name_distribution(
    days: int = Query(default=30, ge=1),
    top: int = Query(default=50, ge=1),
    conn: Session = Depends(get_session),
) -> AxisNameDistributionResponse:
    result = compute_axis_name_distribution(conn, days=days, top=top)
    return AxisNameDistributionResponse.model_validate(result)