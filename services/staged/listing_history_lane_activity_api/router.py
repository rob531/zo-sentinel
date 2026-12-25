"""HTTP surface for listing-history lane activity."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_history_lane_activity

router = APIRouter(prefix="/api/listing-history", tags=["listing-history"])


class LaneActivity(BaseModel):
    lane: str
    changes: int
    servers: int


class ChangedFieldActivity(BaseModel):
    field: str
    changes: int


class LaneActivityResponse(BaseModel):
    days: int
    total_changes: int
    distinct_servers: int
    by_lane: list[LaneActivity]
    by_changed_field: list[ChangedFieldActivity]


@router.get("/lane-activity", response_model=LaneActivityResponse)
def get_lane_activity(
    days: int = Query(30),
    db: Session = Depends(get_session),
) -> LaneActivityResponse:
    days = max(1, min(365, days))
    result = listing_history_lane_activity(db, days)
    return LaneActivityResponse(**result)