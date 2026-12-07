"""HTTP surface for vulnerability severity breakdowns by risk tier."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import fetch

router = APIRouter(prefix="/api", tags=["vulnerability"])


class SeverityTotals(BaseModel):
    servers_with_vulns: int
    advisories: int
    links: int


class RiskTierSeverity(BaseModel):
    risk_tier: str
    servers: int
    critical: int
    high: int
    medium: int
    low: int


class AdvisoryExposure(BaseModel):
    advisory_id: str
    summary: str
    severity: str
    affected_servers: int


class SeverityByTierResponse(BaseModel):
    as_of: str
    totals: SeverityTotals
    by_tier: list[RiskTierSeverity]
    top_advisories: list[AdvisoryExposure]


@router.get(
    "/vuln/severity-by-tier",
    response_model=SeverityByTierResponse,
)
def severity_by_tier(db: Session = Depends(get_session)) -> SeverityByTierResponse:
    return SeverityByTierResponse(**fetch(db))