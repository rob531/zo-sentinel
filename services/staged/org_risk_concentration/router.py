"""router.py -- the service's HTTP surface for organization risk concentration.

Exposes `router` for spine mounting and delegates all data access to the
service logic through the application's real database session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_org_risk_concentration

router = APIRouter(prefix="/api/orgs", tags=["orgs"])


class TierCounts(BaseModel):
    HIGH: int
    MEDIUM: int
    LOW: int
    UNASSAYED: int


class OrgRiskConcentration(BaseModel):
    org_id: str
    org_name: str
    server_count: int
    tier_counts: TierCounts
    concentration_pct: float
    top_server_ids: list[str]


class OrgRiskConcentrationResponse(BaseModel):
    orgs: list[OrgRiskConcentration]


@router.get(
    "/risk-concentration",
    response_model=OrgRiskConcentrationResponse,
)
def org_risk_concentration(
    db: Session = Depends(get_session),
) -> OrgRiskConcentrationResponse:
    result = get_org_risk_concentration(db)
    orgs = result.get("orgs", []) if isinstance(result, dict) else result
    return OrgRiskConcentrationResponse(orgs=orgs)