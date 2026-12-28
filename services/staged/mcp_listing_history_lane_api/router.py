"""HTTP surface for listing-history lane aggregation."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_history_lanes

router = APIRouter(prefix="/api/listing-history", tags=["listing-history"])


class ListingHistoryLaneResponse(BaseModel):
    lane: str
    listings: int
    distinct_servers: int
    distinct_listing_sha256: int
    first_seen: datetime | None
    last_seen: datetime | None
    changed_fields: list[str]


class ListingHistoryRegistryResponse(BaseModel):
    registry_source: str
    listings: int


class ListingHistoryLanesResponse(BaseModel):
    generated_at: datetime
    total_listings: int
    lanes: list[ListingHistoryLaneResponse]
    registries: list[ListingHistoryRegistryResponse]


@router.get("/lanes", response_model=ListingHistoryLanesResponse)
def get_listing_history_lanes(
    db: Session = Depends(get_session),
) -> ListingHistoryLanesResponse:
    return ListingHistoryLanesResponse(**listing_history_lanes(db))