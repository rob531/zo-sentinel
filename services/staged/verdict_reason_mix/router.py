"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, validator
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import verdict_reason_mix

router = APIRouter(prefix="/api/verdict", tags=["verdict_reason_mix"])


class ReasonItem(BaseModel):
    reason: str
    count: int


class BucketItem(BaseModel):
    key: str | None
    count: int
    avg_trust_score: float | None
    top_reasons: list[ReasonItem]


class VerdictReasonMixResponse(BaseModel):
    group_by: str
    total: int
    buckets: list[BucketItem]


@router.get(
    "/reason-mix",
    response_model=VerdictReasonMixResponse,
    summary="Mixed verdict/reason analytics",
)
def get_reason_mix(
    group_by: str = Query(
        "verdict",
        description="Group results by 'verdict' or 'source'",
        regex="^(verdict|source)$",
    ),
    limit: int = Query(
        20,
        ge=1,
        le=100,
        description="Maximum number of buckets to return (1‑100)",
    ),
    db: Session = Depends(get_session),
) -> VerdictReasonMixResponse:
    """
    Return aggregated analytics mixing verdict classes with the most common
    `verdict_reasoning` phrases. The heavy lifting is performed in
    `services.staged.verdict_reason_mix.logic.verdict_reason_mix`.
    """
    result = verdict_reason_mix(db, group_by=group_by, limit=limit)
    return VerdictReasonMixResponse(**result)