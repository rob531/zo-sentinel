from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_change_field_taxonomy

router = APIRouter(prefix="/api", tags=["listing-change-field-taxonomy"])


class FieldChange(BaseModel):
    field: str
    count: int
    pct: float


class LaneChange(BaseModel):
    lane: str
    count: int


class ChurnServer(BaseModel):
    server_id: str
    changes: int
    last_changed_at: str | None = None


class ListingChangeFieldTaxonomyResponse(BaseModel):
    days: int
    total_changes: int
    servers_changed: int
    by_field: list[FieldChange]
    by_lane: list[LaneChange]
    top_churn_servers: list[ChurnServer]
    unchanged_ratio_pct: float


@router.get(
    "/registry/listing-change-taxonomy",
    response_model=ListingChangeFieldTaxonomyResponse,
)
def get_listing_change_field_taxonomy(
    db: Session = Depends(get_session),
    days: int = Query(1, ge=1, le=365),
) -> ListingChangeFieldTaxonomyResponse:
    return ListingChangeFieldTaxonomyResponse(
        **listing_change_field_taxonomy(db, days=days)
    )