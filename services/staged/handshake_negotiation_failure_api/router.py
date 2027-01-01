"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the logic layer.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_negotiation_failure_stats


router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class Summary(BaseModel):
    readings: int
    init_failures: int
    tools_failures: int
    both_failed: int
    init_failure_rate: float
    tools_failure_rate: float


class ByDateItem(BaseModel):
    date: str
    readings: int
    init_failures: int
    tools_failures: int
    both_failed: int


class FailingProtocolVersionItem(BaseModel):
    protocol_version: str | None
    count: int


class NegotiationFailureResponse(BaseModel):
    days: int
    summary: Summary
    by_date: list[ByDateItem]
    failing_protocol_versions: list[FailingProtocolVersionItem]


@router.get(
    "/negotiation-failures",
    response_model=NegotiationFailureResponse,
    summary="Negotiation failure statistics for MCP handshakes",
)
def get_negotiation_failures(
    days: int = Query(..., description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> NegotiationFailureResponse:
    """Return negotiation‑failure statistics for the past *days* days."""
    result = get_negotiation_failure_stats(db, days)
    return NegotiationFailureResponse(**result)