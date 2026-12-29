"""HTTP surface for the API key organization concentration report."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import org_concentration_report

router = APIRouter(prefix="/api", tags=["api-key-org-concentration"])


class OrgKeyConcentration(BaseModel):
    org_id: str
    org_name: str
    keys: int
    share: float


class OrgConcentrationResponse(BaseModel):
    orgs: list[OrgKeyConcentration]
    total_keys: int
    top_share: float
    orphan_keys: int


@router.get(
    "/api-keys/org-concentration",
    response_model=OrgConcentrationResponse,
)
def get_org_concentration(
    db: Session = Depends(get_session),
) -> OrgConcentrationResponse:
    return OrgConcentrationResponse(**org_concentration_report(db))