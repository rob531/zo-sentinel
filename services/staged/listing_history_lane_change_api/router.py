"""HTTP surface for listing history lane-change reporting."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_lane_changes

router = APIRouter(prefix="/api", tags=["listing-history"])


class LaneChangeResponse(BaseModel):
    lane: str
    observations: int
    distinct_servers: int
    changed_events: int
    servers_with_changes: int
    latest_observed_at: Optional[datetime]


class LaneChangesResponse(BaseModel):
    days: int
    lanes: list[LaneChangeResponse]


@router.get("/listings/lane-changes", response_model=LaneChangesResponse)
def get_listing_lane_changes(
    lane: Optional[str] = Query(default=None),
    days: int = Query(default=30),
    db: Session = Depends(get_session),
) -> LaneChangesResponse:
    requested_days = max(1, min(365, days))
    result = compute_lane_changes(db, days=requested_days, lane=lane)
    return LaneChangesResponse(
        days=result["days"],
        lanes=[LaneChangeResponse(**item) for item in result["lanes"]],
    )