"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing the tier‑assignment‑latency endpoint.
Injects the real Session via Depends(get_session) and delegates to
logic.py. Relative imports keep the module usable in both staged and
active service directories.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List

from app.db import get_session

# The logic module provides the core computation.
# The function name follows the service name.
from .logic import tier_assignment_latency

router = APIRouter(prefix="/api/tiers", tags=["tier_assignment_latency"])


class TierInfo(BaseModel):
    tier: str
    servers: int
    median_lag_hours: float | None
    p90_lag_hours: float | None
    stale_tier_servers: int


class AssignmentLatencyResponse(BaseModel):
    hours: int
    tiers: List[TierInfo]
    stale_total: int


@router.get(
    "/assignment-latency",
    response_model=AssignmentLatencyResponse,
    summary="Latency between tier assignment and latest axis score",
)
def get_assignment_latency(
    hours: int = Query(..., description="Number of hours to look back"),
    db: Session = Depends(get_session),
) -> AssignmentLatencyResponse:
    """
    Return per‑risk‑tier statistics about the lag between a server's most
    recent axis‑score timestamp and its `last_assessed` timestamp in the
    server registry.

    The heavy lifting is performed in `services.staged.tier_assignment_latency.logic`.
    """
    result = tier_assignment_latency(hours=hours, db=db)

    # The logic function already returns a dict matching the response model,
    # but we construct the model explicitly for type safety.
    return AssignmentLatencyResponse(**result)