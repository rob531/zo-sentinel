"""HTTP surface for listing-history lane churn analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import listing_history_lane_churn

router = APIRouter(prefix="/api/listing-history", tags=["listing-history"])


class LaneChurn(BaseModel):
    lane: str
    listings: int
    servers: int
    avg_changed_fields: float


class LaneChurnResponse(BaseModel):
    days: int
    lanes: list[LaneChurn]


@router.get("/lane-churn", response_model=LaneChurnResponse)
def get_lane_churn(
    days: int = 30,
    db: Session = Depends(get_session),
) -> LaneChurnResponse:
    result = listing_history_lane_churn(db, days)
    lanes = result.get("lanes", []) if isinstance(result, dict) else result
    return LaneChurnResponse(days=days, lanes=lanes)