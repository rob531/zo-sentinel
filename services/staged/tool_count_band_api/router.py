"""HTTP surface for the tool count band service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_count_band

router = APIRouter(prefix="/api/tools", tags=["tools"])


class ToolCountBand(BaseModel):
    band: str
    servers: int
    median_tools: float | None


class ToolCountBandResponse(BaseModel):
    bands: list[ToolCountBand]
    total_servers: int
    total_tools: int
    source: str | None


@router.get("/count-band", response_model=ToolCountBandResponse)
def get_tool_count_band(
    source: str | None = None,
    db: Session = Depends(get_session),
) -> ToolCountBandResponse:
    result = tool_count_band(db, source)
    return ToolCountBandResponse(**result)