"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_count_distribution

router = APIRouter(prefix="/api/handshake", tags=["mcp-handshake"])


class ToolCountBand(BaseModel):
    band: str
    count: int
    pct: float


class ToolCountDistributionResponse(BaseModel):
    total: int
    bands: list[ToolCountBand]


@router.get(
    "/tool-count-distribution",
    response_model=ToolCountDistributionResponse,
)
def get_tool_count_distribution(
    db: Session = Depends(get_session),
) -> ToolCountDistributionResponse:
    result = tool_count_distribution(db)
    return ToolCountDistributionResponse(
        total=result["total"],
        bands=result["bands"],
    )