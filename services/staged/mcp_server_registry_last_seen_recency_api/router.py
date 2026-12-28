"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import last_seen_recency

router = APIRouter(prefix="/api", tags=["registry"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class SourceCount(BaseModel):
    registry_source: str
    count: int


class LastSeenRecencyResponse(BaseModel):
    buckets: list[BucketCount]
    total: int
    by_source: list[SourceCount]
    window_days: int


@router.get(
    "/registry/last-seen-recency",
    response_model=LastSeenRecencyResponse,
)
def get_last_seen_recency(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=0),
) -> LastSeenRecencyResponse:
    result = last_seen_recency(db, days)
    return LastSeenRecencyResponse(
        buckets=[BucketCount(**item) for item in result["buckets"]],
        total=result["total"],
        by_source=[SourceCount(**item) for item in result["by_source"]],
        window_days=result["window_days"],
    )