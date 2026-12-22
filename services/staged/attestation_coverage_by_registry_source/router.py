"""HTTP surface for attestation coverage grouped by registry source."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_coverage_by_registry_source
except ImportError:
    try:
        from .logic import coverage_by_registry_source as get_coverage_by_registry_source
    except ImportError:
        from .logic import attestation_coverage_by_registry_source as get_coverage_by_registry_source

router = APIRouter(
    prefix="/api",
    tags=["attestations"],
)


class RegistrySourceCoverage(BaseModel):
    registry_source: str
    servers: int
    attested: int
    recent_attested: int
    unattested: int
    coverage_pct: float


class CoverageTotals(BaseModel):
    servers: int
    attested: int
    unattested: int
    coverage_pct: float


class AttestationCoverageResponse(BaseModel):
    generated_at: datetime
    sources: list[RegistrySourceCoverage]
    totals: CoverageTotals


@router.get(
    "/attestations/coverage-by-source",
    response_model=AttestationCoverageResponse,
)
def get_attestation_coverage_by_source(
    db: Session = Depends(get_session),
) -> AttestationCoverageResponse:
    result: Any = get_coverage_by_registry_source(db)
    return AttestationCoverageResponse.model_validate(result)