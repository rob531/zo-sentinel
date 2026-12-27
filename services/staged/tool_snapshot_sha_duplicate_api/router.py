"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import list_sha_duplicate_groups

router = APIRouter(
    prefix="/api/tool-snapshots/sha-duplicates",
    tags=["tool-snapshots"],
)


class DuplicateGroupResponse(BaseModel):
    tool_sha256: str
    tool_names: list[str]
    server_count: int
    server_ids: list[int | str]
    last_seen: datetime | None = None


class ShaDuplicateResponse(BaseModel):
    days: int
    duplicate_count: int
    groups: list[DuplicateGroupResponse]


@router.get("", response_model=ShaDuplicateResponse)
def get_sha_duplicates(
    days: int = Query(default=30, ge=1),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_session),
) -> ShaDuplicateResponse:
    result = list_sha_duplicate_groups(
        db,
        days=days,
        limit=limit,
        offset=offset,
    )

    if isinstance(result, tuple):
        duplicate_count, groups = result
    else:
        duplicate_count = result.get("duplicate_count", len(result.get("groups", [])))
        groups = result.get("groups", [])

    return ShaDuplicateResponse(
        days=days,
        duplicate_count=duplicate_count,
        groups=groups,
    )