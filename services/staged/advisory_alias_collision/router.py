"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_alias_collisions

router = APIRouter(prefix="/api", tags=["advisory_alias_collision"])


class CollisionRow(BaseModel):
    alias: str
    advisory_count: int
    advisory_ids: List[str]
    feeds: List[str]
    severities: List[str]
    first_published_at: datetime | None
    last_published_at: datetime | None


class CollisionsResponse(BaseModel):
    collisions: List[CollisionRow]
    total_advisories: int
    total_aliases: int
    collision_count: int
    unclaimed_advisory_count: int


@router.get(
    "/advisory-alias-collisions",
    response_model=CollisionsResponse,
    summary="Report advisory alias collisions",
)
def get_advisory_alias_collisions(
    db: Session = Depends(get_session),
) -> CollisionsResponse:
    """Delegate to the logic layer and return the structured response."""
    result = advisory_alias_collisions(db)
    return CollisionsResponse(**result)