"""HTTP surface for listing SHA-256 duplicate detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import sha256_duplicate_groups

router = APIRouter(prefix="/api", tags=["listing-history"])


class Sha256DuplicateGroup(BaseModel):
    listing_sha256: str
    rows: int
    servers: int
    server_ids: list[str]


class Sha256DuplicatesResponse(BaseModel):
    min_group: int
    groups: list[Sha256DuplicateGroup]
    group_count: int
    rows_involved: int


@router.get(
    "/listing-history/sha256-duplicates",
    response_model=Sha256DuplicatesResponse,
)
def get_sha256_duplicates(
    min_group: int = 2,
    db: Session = Depends(get_session),
) -> Sha256DuplicatesResponse:
    result = sha256_duplicate_groups(db, min_group)
    return Sha256DuplicatesResponse(
        min_group=min_group,
        groups=result["groups"],
        group_count=result["group_count"],
        rows_involved=result["rows_involved"],
    )