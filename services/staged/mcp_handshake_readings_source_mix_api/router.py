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

from .logic import compute_source_mix

router = APIRouter(prefix="/api", tags=["handshake-readings"])


class SourceMixBucket(BaseModel):
    source: str
    count: int
    pct: float


class SourceMixResponse(BaseModel):
    total: int
    distinct: int
    mix: list[SourceMixBucket]


@router.get("/handshake-readings/source-mix", response_model=SourceMixResponse)
def get_source_mix(
    limit: int = 50,
    db: Session = Depends(get_session),
) -> SourceMixResponse:
    result = compute_source_mix(db)
    buckets = [SourceMixBucket(**bucket) for bucket in result["mix"]]
    return SourceMixResponse(
        total=result["total"],
        distinct=result["distinct"],
        mix=buckets[: max(limit, 0)],
    )