"""HTTP surface for registry verdict and risk-tier consistency reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import verdict_tier_consistency

router = APIRouter(prefix="/api", tags=["registry-verdict-tier-consistency"])


class RegistrySourceConsistency(BaseModel):
    registry_source: str
    total: int
    inconsistent: int


class VerdictTierSample(BaseModel):
    server_id: str
    name: str | None
    verdict: str | None
    risk_tier: str | None
    consistent: bool


class VerdictTierConsistencyResponse(BaseModel):
    total: int
    labelled: int
    consistent: int
    inconsistent: int
    unset: int
    consistency_pct: float
    by_registry_source: list[RegistrySourceConsistency]
    samples: list[VerdictTierSample]


@router.get(
    "/registry/verdict-tier-consistency",
    response_model=VerdictTierConsistencyResponse,
)
def get_verdict_tier_consistency(
    db: Session = Depends(get_session),
) -> VerdictTierConsistencyResponse:
    return VerdictTierConsistencyResponse(**verdict_tier_consistency(db))