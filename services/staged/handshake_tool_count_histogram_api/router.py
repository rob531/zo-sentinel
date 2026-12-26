"""HTTP surface for the handshake tool-count histogram service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_count_histogram

router = APIRouter(prefix="/api", tags=["handshake"])


class BandCount(BaseModel):
    band: str
    count: int


class ToolCountHistogramResponse(BaseModel):
    days: int
    bands: list[BandCount]
    total: int
    servers_with_readings: int


@router.get(
    "/handshake/tool-count-histogram",
    response_model=ToolCountHistogramResponse,
)
def get_tool_count_histogram(
    days: int = Query(default=30),
    db: Session = Depends(get_session),
) -> ToolCountHistogramResponse:
    days = max(1, min(days, 365))
    result = tool_count_histogram(db, days)
    return ToolCountHistogramResponse(
        days=days,
        bands=result["bands"],
        total=result["total"],
        servers_with_readings=result["servers_with_readings"],
    )