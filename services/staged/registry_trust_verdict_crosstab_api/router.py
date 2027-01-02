"""HTTP surface for registry trust and verdict crosstab reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import get_registry_trust_verdict_crosstab as _get_crosstab
except ImportError:
    try:
        from .logic import build_registry_trust_verdict_crosstab as _get_crosstab
    except ImportError:
        from .logic import registry_trust_verdict_crosstab as _get_crosstab

router = APIRouter(prefix="/api/registry", tags=["registry"])


class RegistryTotals(BaseModel):
    servers: int
    with_trust_score: int
    missing_trust_score: int
    distinct_verdicts: int


class RegistryCrosstabEntry(BaseModel):
    band: str
    verdict: str
    count: int


class RegistryRiskTierEntry(BaseModel):
    risk_tier: str
    count: int
    mean_trust_score: float | None
    mean_confidence: float | None
    missing_trust_score: int


class RegistrySourceEntry(BaseModel):
    registry_source: str
    count: int
    mean_trust_score: float | None


class RegistryTrustVerdictCrosstabResponse(BaseModel):
    generated_at: str
    totals: RegistryTotals
    crosstab: list[RegistryCrosstabEntry]
    by_risk_tier: list[RegistryRiskTierEntry]
    by_source: list[RegistrySourceEntry]


@router.get(
    "/trust-verdict-crosstab",
    response_model=RegistryTrustVerdictCrosstabResponse,
)
def get_registry_trust_verdict_crosstab(
    db: Session = Depends(get_session),
) -> RegistryTrustVerdictCrosstabResponse:
    result = _get_crosstab(db)
    return RegistryTrustVerdictCrosstabResponse(**result)


__all__ = ["router", "RegistryTrustVerdictCrosstabResponse"]