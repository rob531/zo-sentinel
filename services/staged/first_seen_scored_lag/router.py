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

from .logic import first_seen_scored_lag

router = APIRouter(prefix="/api", tags=["first_seen_scored_lag"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class FirstSeenScoredLagResponse(BaseModel):
    buckets: list[BucketCount]
    never_scored: int
    median_lag_hours: float | None
    generated_at: str


@router.get(
    "/scoring/first-seen-scored-lag",
    response_model=FirstSeenScoredLagResponse,
)
def get_first_seen_scored_lag(
    db: Session = Depends(get_session),
) -> FirstSeenScoredLagResponse:
    result = first_seen_scored_lag(db)
    return FirstSeenScoredLagResponse(**result)