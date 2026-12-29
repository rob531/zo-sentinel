"""HTTP surface for the listing SHA-256 duplicate registry signal."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import duplicate_sha256_report

router = APIRouter(prefix="/api/registry", tags=["registry"])


class DuplicateRow(BaseModel):
    listing_sha256: str
    server_ids: list[str]
    observation_count: int
    first_seen: datetime | None
    last_seen: datetime | None


class DuplicateResponse(BaseModel):
    duplicate_count: int
    total_rows: int
    duplicates: list[DuplicateRow]


@router.get("/listing-sha-duplicate", response_model=DuplicateResponse)
def get_listing_sha_duplicates(
    db: Session = Depends(get_session),
) -> DuplicateResponse:
    report = duplicate_sha256_report(db)
    return DuplicateResponse(**report)