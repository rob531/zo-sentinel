"""HTTP surface for listing-history changed-field profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_field_profile

router = APIRouter(
    prefix="/api",
    tags=["listing-history-changed-field-profile"],
)


class ChangedFieldProfile(BaseModel):
    changed_field: str
    occurrence_count: int
    distinct_servers: int


class ChangedFieldProfileResponse(BaseModel):
    days: int
    fields: list[ChangedFieldProfile]


@router.get(
    "/listings/changed-fields",
    response_model=ChangedFieldProfileResponse,
)
def get_changed_fields(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> ChangedFieldProfileResponse:
    fields = changed_field_profile(db, days)
    return ChangedFieldProfileResponse(days=days, fields=fields)