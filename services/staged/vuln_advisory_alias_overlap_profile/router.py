"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import alias_overlap_profile

router = APIRouter(prefix="/api/vuln/advisories/alias-overlap", tags=["vuln"])


class SeverityCounts(BaseModel):
    severities: dict[str, int]


class AliasCount(BaseModel):
    alias: str
    count: int


class FeedAliasOverlap(BaseModel):
    feed: str
    advisory_count: int
    alias_bearing: int
    duplicate_alias_pairs: int
    severities: dict[str, int]
    top_aliases: list[AliasCount]


class AliasOverlapResponse(BaseModel):
    feeds: list[FeedAliasOverlap]
    generated_at: str


@router.get("", response_model=AliasOverlapResponse)
def get_alias_overlap(
    db: Session = Depends(get_session),
) -> AliasOverlapResponse:
    return alias_overlap_profile(db)