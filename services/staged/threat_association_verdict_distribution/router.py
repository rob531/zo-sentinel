"""router.py -- the service's HTTP surface for threat-association summaries."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import read_threat_association_summary


router = APIRouter(prefix="/api", tags=["threat-association-verdict-distribution"])


class ThreatAssociationTypeSummary(BaseModel):
    type: str
    count: int
    avg_confidence: float


class ThreatAssociationTierSummary(BaseModel):
    risk_tier: str
    count: int


class ThreatAssociationSummaryResponse(BaseModel):
    total: int
    by_type: list[ThreatAssociationTypeSummary]
    by_tier: list[ThreatAssociationTierSummary]


@router.get(
    "/threat/associations/summary",
    response_model=ThreatAssociationSummaryResponse,
)
def get_threat_association_summary(
    limit: int = Query(default=50, ge=1),
    db: Session = Depends(get_session),
) -> ThreatAssociationSummaryResponse:
    summary = read_threat_association_summary(db, limit=limit)
    return ThreatAssociationSummaryResponse(
        total=summary["total"],
        by_type=sorted(
            summary["by_type"],
            key=lambda item: (-item["count"], item["type"]),
        ),
        by_tier=sorted(
            summary["by_tier"],
            key=lambda item: (-item["count"], item["risk_tier"]),
        ),
    )