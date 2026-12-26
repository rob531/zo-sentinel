"""HTTP surface for the registry verdict and risk-tier distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .contract import VerdictTierDistributionResponse
from .logic import compute_verdict_tier_distribution

router = APIRouter(prefix="/api", tags=["registry"])


@router.get(
    "/registry/verdict-tier-distribution",
    response_model=VerdictTierDistributionResponse,
)
def get_verdict_tier_distribution(
    registry_source: str | None = Query(default=None),
    min_confidence: float = Query(default=0.0, ge=0.0, le=1.0),
    db: Session = Depends(get_session),
) -> VerdictTierDistributionResponse:
    result = compute_verdict_tier_distribution(
        db,
        registry_source=registry_source,
        min_confidence=min_confidence,
    )
    return VerdictTierDistributionResponse(**result)