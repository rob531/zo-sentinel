"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting and delegates advisory alias-conflict
analysis to the service's real data layer.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import detect_alias_conflicts

router = APIRouter(prefix="/api", tags=["vuln-advisories"])


class AliasConflict(BaseModel):
    alias: str
    advisory_ids: list[str]
    count: int


class AliasConflictResponse(BaseModel):
    conflicts: list[AliasConflict]
    total_conflicts: int
    advisories_scanned: int
    truncated: bool


@router.get("/vuln/alias-conflicts", response_model=AliasConflictResponse)
def get_alias_conflicts(
    limit: int = Query(default=50, ge=1, le=1000),
    db: Session = Depends(get_session),
) -> AliasConflictResponse:
    result = detect_alias_conflicts(db, limit=limit)
    return AliasConflictResponse(**result)