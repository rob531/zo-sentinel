"""HTTP surface for the listing-history lane observation mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_history_lane_observation_mix

router = APIRouter(
    prefix="/api/listing-history",
    tags=["listing-history"],
)


class LaneObservation(BaseModel):
    lane: str | None
    rows: int
    servers: int


class RegistrySourceObservation(BaseModel):
    registry_source: str | None
    rows: int
    servers: int


class ChangedFieldsObservation(BaseModel):
    changed_fields: str | None
    rows: int


class ListingHistoryLaneObservationMixResponse(BaseModel):
    days: int
    total_rows: int
    distinct_servers: int
    distinct_listing_sha256: int
    by_lane: list[LaneObservation]
    by_registry_source: list[RegistrySourceObservation]
    changed_fields_top: list[ChangedFieldsObservation]


@router.get(
    "/lane-mix",
    response_model=ListingHistoryLaneObservationMixResponse,
)
def get_listing_history_lane_observation_mix(
    days: int = 30,
    db: Session = Depends(get_session),
) -> ListingHistoryLaneObservationMixResponse:
    payload = listing_history_lane_observation_mix(db, days)
    return ListingHistoryLaneObservationMixResponse(**payload)