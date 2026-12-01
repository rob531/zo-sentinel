"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The service's core logic lives in ``logic.py``; we import the function that
# performs the DB query and trust‑gate evaluation.
from .logic import get_published_vs_stored

router = APIRouter(prefix="/api", tags=["published_risk_comparison"])


class PublishedRiskRow(BaseModel):
    server_id: int
    server_name: str
    url: str
    stored_p_top: float
    stored_overall_risk: float
    published_overall_risk: float
    gap: float = Field(..., description="published_overall_risk - stored_p_top, rounded to 2dp")
    trust_gate_verdict: str
    risk_tier: str


class PublishedRiskResponse(BaseModel):
    total: int
    rows: list[PublishedRiskRow]


@router.get(
    "/risk/published-vs-stored",
    response_model=PublishedRiskResponse,
    summary="Compare stored overall risk with published overall risk",
)
def published_vs_stored_endpoint(
    limit: int = Query(
        100,
        ge=1,
        le=500,
        description="Maximum number of rows to return (clamped to 1‑500)",
    ),
    db: Session = Depends(get_session),
) -> PublishedRiskResponse:
    """
    Return a list of servers with their stored overall risk score,
    the published overall risk derived via ``trust_gating_override.trust_gate``,
    and the gap between the two values.
    """
    rows = get_published_vs_stored(limit=limit, db=db)
    return PublishedRiskResponse(total=len(rows), rows=rows)