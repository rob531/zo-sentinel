"""HTTP surface for listing-history changed-field frequency analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_field_frequency

router = APIRouter(
    prefix="/api/listing-history",
    tags=["listing-history"],
)


class ChangedFieldFrequencyRow(BaseModel):
    changed_fields: str
    count: int
    servers: int
    last_seen: str


class ChangedFieldFrequencyResponse(BaseModel):
    rows: list[ChangedFieldFrequencyRow]
    total_events: int
    distinct_values: int
    top_n: int


@router.get(
    "/changed-fields",
    response_model=ChangedFieldFrequencyResponse,
)
def get_changed_field_frequency(
    db: Session = Depends(get_session),
    top_n: int = Query(default=25, ge=1, le=100),
) -> ChangedFieldFrequencyResponse:
    rows = db.execute(
        select(
            McpListingHistory.changed_fields,
            McpListingHistory.server_id,
            McpListingHistory.observed_at,
        )
    ).mappings().all()

    frequencies = changed_field_frequency(
        [dict(row) for row in rows],
        top_n=max(len(rows), 1),
    )

    return ChangedFieldFrequencyResponse(
        rows=frequencies[:top_n],
        total_events=len(rows),
        distinct_values=len(frequencies),
        top_n=top_n,
    )