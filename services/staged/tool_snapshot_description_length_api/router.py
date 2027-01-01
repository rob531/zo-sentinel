"""HTTP surface for the tool snapshot description-length API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_description_length_stats

router = APIRouter(
    prefix="/api/tool-snapshots",
    tags=["tool-snapshots"],
)


class LengthBucket(BaseModel):
    band: str
    min_chars: int
    max_chars: int | None
    count: int


class DescriptionStats(BaseModel):
    min: int
    median: float
    max: int
    empty_count: int


class LongestDescription(BaseModel):
    server_id: str
    tool_name: str
    chars: int
    title: str | None


class DescriptionLengthResponse(BaseModel):
    days: int
    total_tools: int
    distinct_servers: int
    length_buckets: list[LengthBucket]
    stats: DescriptionStats
    longest: list[LongestDescription]


@router.get(
    "/description-length",
    response_model=DescriptionLengthResponse,
)
def description_length(
    days: int = Query(..., ge=1),
    db: Session = Depends(get_session),
) -> DescriptionLengthResponse:
    return get_description_length_stats(db, days)