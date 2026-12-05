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
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_verdict_risk_tier_mismatches

router = APIRouter(prefix="/api/registry", tags=["verdict_risk_tier_mismatch"])


class MismatchRow(BaseModel):
    server_id: str
    name: str | None = None
    registry_source: str | None = None
    verdict: str | None = None
    risk_tier: str | None = None
    implied_tier: str
    overall_risk: float | None = None
    trust_score: float | None = None
    last_assessed: datetime | None = None


class VerdictRiskTierMismatchResponse(BaseModel):
    mismatches: list[MismatchRow] = Field(default_factory=list)
    mismatch_count: int
    examined: int
    checked_at: datetime


@router.get(
    "/verdict-tier-mismatch",
    response_model=VerdictRiskTierMismatchResponse,
)
def get_verdict_risk_tier_mismatch(
    limit: int = Query(
        100,
        ge=1,
        le=500,
        description="Maximum number of mismatch rows to return",
    ),
    db: Session = Depends(get_session),
) -> VerdictRiskTierMismatchResponse:
    rows, mismatch_count, examined, checked_at = get_verdict_risk_tier_mismatches(
        db, limit=limit
    )
    mismatches = [MismatchRow(**row) for row in rows]
    return VerdictRiskTierMismatchResponse(
        mismatches=mismatches,
        mismatch_count=mismatch_count,
        examined=examined,
        checked_at=checked_at,
    )