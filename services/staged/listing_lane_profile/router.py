"""HTTP surface for the listing lane profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_lane_profile

router = APIRouter(prefix="/api/registry", tags=["listing_lane_profile"])


class LaneProfile(BaseModel):
    lane: str | None
    row_count: int
    server_count: int
    distinct_listings: int
    avg_description_len: float | None
    max_description_len: int | None
    top_changed_fields: str | None


class RegistrySourceProfile(BaseModel):
    registry_source: str | None
    row_count: int
    server_count: int


class ListingLanesResponse(BaseModel):
    total_rows: int
    lanes: list[LaneProfile]
    registry_sources: list[RegistrySourceProfile]


@router.get("/listing-lanes", response_model=ListingLanesResponse)
def get_listing_lanes(db: Session = Depends(get_session)) -> ListingLanesResponse:
    return ListingLanesResponse(**listing_lane_profile(db))