"""HTTP surface for listing history change event rate metrics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_history_change_event_rate

router = APIRouter(prefix="/api/registry", tags=["registry"])


class DailyChangeRate(BaseModel):
    date: str
    events: int
    servers: int
    content_rewrites: int


class LaneChangeRate(BaseModel):
    lane: str
    events: int
    servers: int


class ChangeRateTotals(BaseModel):
    events: int
    servers: int


class ListingChangeEventRateResponse(BaseModel):
    days: int
    daily: list[DailyChangeRate]
    by_lane: list[LaneChangeRate]
    totals: ChangeRateTotals
    generated_at: str


@router.get(
    "/listing-change-rate",
    response_model=ListingChangeEventRateResponse,
)
def get_listing_change_event_rate(
    db: Session = Depends(get_session),
) -> ListingChangeEventRateResponse:
    result = listing_history_change_event_rate(db)
    return ListingChangeEventRateResponse(**result)