"""HTTP surface for vulnerability link confidence-tier aggregation."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import vuln_link_confidence_tier


router = APIRouter(prefix="/api/vuln", tags=["vuln"])


class ConfidenceSeverityBand(BaseModel):
    confidence_band: str
    severity_band: str
    link_count: int
    server_count: int
    tier_mix: dict[str, int]


class LinkConfidenceTotals(BaseModel):
    links: int
    servers: int
    advisories: int


class LinkConfidenceTierResponse(BaseModel):
    bands: list[ConfidenceSeverityBand]
    totals: LinkConfidenceTotals
    generated_at: str


@router.get("/link-confidence-tier", response_model=LinkConfidenceTierResponse)
def get_link_confidence_tier(
    db: Session = Depends(get_session),
    confidence_min: float | None = Query(default=None, ge=0.0, le=1.0),
    severity: str | None = Query(default=None),
) -> LinkConfidenceTierResponse:
    result = vuln_link_confidence_tier(
        db,
        confidence_min=confidence_min,
        severity=severity,
    )
    return LinkConfidenceTierResponse(**result)