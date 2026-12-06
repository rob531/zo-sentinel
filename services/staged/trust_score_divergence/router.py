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

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The logic layer implements the actual query and returns a plain dict.
# The exact function name must match the implementation in `logic.py`.
from .logic import trust_score_divergence

router = APIRouter(prefix="/api", tags=["trust_score_divergence"])


class DivergentItem(BaseModel):
    server_id: int
    name: str
    trust_score: float | None = None
    overall_risk: float | None = None
    gap: float
    risk_tier: str | None = None
    verdict: str | None = None
    scored_at: datetime | None = None


class TrustScoreDivergenceResponse(BaseModel):
    threshold: float = Field(..., description="minimum absolute gap to be considered divergent")
    total_compared: int = Field(..., description="number of servers compared")
    divergent_count: int = Field(..., description="servers whose gap exceeds threshold")
    items: List[DivergentItem] = Field(..., description="up to 100 most divergent servers")


@router.get(
    "/scoring/trust-score-divergence",
    response_model=TrustScoreDivergenceResponse,
    summary="Find servers where stored trust_score diverges from latest overall_risk",
)
def get_trust_score_divergence(
    threshold: float = Query(15.0, ge=0.0, description="minimum absolute gap to report"),
    db: Session = Depends(get_session),
) -> TrustScoreDivergenceResponse:
    """
    Return a report of servers whose `trust_score` differs from the most recent
    `overall_risk` axis score by at least `threshold`. The underlying logic
    performs a read‑only ORM query joining `McpServerRegistry` with the latest
    `McpLlmAxisScore` where `axis_name='overall_risk'`.
    """
    result = trust_score_divergence(db=db, threshold=threshold)

    # The logic function is expected to return a dict compatible with the response model.
    return TrustScoreDivergenceResponse(**result)