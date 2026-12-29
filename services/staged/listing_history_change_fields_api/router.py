"""HTTP surface for the listing history change-fields API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_listing_change_fields

router = APIRouter(
    prefix="/api/registry/listing-change-fields",
    tags=["listing-history"],
)


class FieldCount(BaseModel):
    field: str
    count: int


class LaneCount(BaseModel):
    lane: str
    count: int


class ListingChangeFieldsResponse(BaseModel):
    days: int
    total_events: int
    by_field: list[FieldCount]
    by_lane: list[LaneCount]


@router.get("", response_model=ListingChangeFieldsResponse)
def get_listing_change_fields_response(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> ListingChangeFieldsResponse:
    result = get_listing_change_fields(db, days=days)
    return ListingChangeFieldsResponse(**result)