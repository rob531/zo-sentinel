"""router.py -- the service's HTTP surface.

Exposes `router` and delegates lane-gap aggregation to the real data layer.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import lane_gap

router = APIRouter(prefix="/api/listings", tags=["listing-history"])


class LaneGapItem(BaseModel):
    lane: str
    server_count: int
    sha_count: int
    stale_server_count: int


class LaneGapResponse(BaseModel):
    lanes: list[LaneGapItem]
    total_lanes: int


@router.get("/lane-gap", response_model=LaneGapResponse)
def get_lane_gap(db: Session = Depends(get_session)) -> LaneGapResponse:
    result = lane_gap(db)
    return LaneGapResponse(
        lanes=[LaneGapItem(**item) for item in result["lanes"]],
        total_lanes=result["total_lanes"],
    )