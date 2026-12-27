"""HTTP surface for MCP handshake capability-count analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import capability_count_distribution

router = APIRouter(prefix="/api", tags=["mcp-handshake"])


class CapabilityCountBand(BaseModel):
    count: int
    readings: int


class TopCapabilityKey(BaseModel):
    key: str
    readings: int


class CapabilityCountsResponse(BaseModel):
    capability_count_bands: list[CapabilityCountBand]
    top_capability_keys: list[TopCapabilityKey]
    total_readings: int


@router.get(
    "/handshake/capability-counts",
    response_model=CapabilityCountsResponse,
)
def get_capability_counts(
    db: Session = Depends(get_session),
) -> CapabilityCountsResponse:
    return CapabilityCountsResponse(**capability_count_distribution(db))