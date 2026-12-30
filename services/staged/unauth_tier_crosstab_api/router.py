"""HTTP surface for unauthenticated-access tier cross-tabulation."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_tier_crosstab

router = APIRouter(prefix="/api/unauth", tags=["unauth"])


class TierMatrixEntry(BaseModel):
    risk_tier: str | None
    unauth_access: str
    count: int


class RegistrySourceRollup(BaseModel):
    registry_source: str | None
    unauth_servers: int
    scored_servers: int
    avg_trust_score: float | None


class CrosstabTotals(BaseModel):
    servers: int
    unauth_servers: int


class TierCrosstabResponse(BaseModel):
    generated_at: str
    matrix: list[TierMatrixEntry]
    by_source: list[RegistrySourceRollup]
    totals: CrosstabTotals


@router.get("/tier-crosstab", response_model=TierCrosstabResponse)
def get_unauth_tier_crosstab(
    db: Session = Depends(get_session),
) -> TierCrosstabResponse:
    return TierCrosstabResponse.model_validate(get_tier_crosstab(db))