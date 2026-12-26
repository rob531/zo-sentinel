"""HTTP surface for vulnerability advisory content-hash duplicate detection."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import find_content_hash_duplicates

router = APIRouter(
    prefix="/api/vuln",
    tags=["vuln-advisory-content-hash-duplicates"],
)


class DuplicateContentHashGroup(BaseModel):
    content_hash: str
    feeds: list[str]
    packages: list[str]
    advisory_ids: list[int]
    latest_published_at: datetime | None


class DuplicateContentHashResponse(BaseModel):
    duplicate_count: int
    groups: list[DuplicateContentHashGroup]


@router.get(
    "/advisory-content-hash-duplicates",
    response_model=DuplicateContentHashResponse,
)
def get_content_hash_duplicates(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> DuplicateContentHashResponse:
    result = find_content_hash_duplicates(db, limit=limit, offset=offset)
    return DuplicateContentHashResponse.model_validate(result)