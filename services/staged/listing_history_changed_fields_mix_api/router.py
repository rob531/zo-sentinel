"""HTTP surface for listing-history changed-fields mix analytics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_fields_mix

router = APIRouter(
    prefix="/api/listing-history",
    tags=["listing-history"],
)


class ChangedFieldBucket(BaseModel):
    changed_field: str
    observation_count: int
    distinct_servers: int
    latest_observed_at: datetime | None


class UnknownChangedFieldsBucket(BaseModel):
    observation_count: int
    distinct_servers: int


class ChangedFieldsMixResponse(BaseModel):
    total_rows: int
    buckets: list[ChangedFieldBucket]
    unknown_bucket: UnknownChangedFieldsBucket


@router.get("/changed-fields-mix", response_model=ChangedFieldsMixResponse)
def get_changed_fields_mix(
    db: Session = Depends(get_session),
) -> ChangedFieldsMixResponse:
    result = changed_fields_mix(db)
    return ChangedFieldsMixResponse.model_validate(result)