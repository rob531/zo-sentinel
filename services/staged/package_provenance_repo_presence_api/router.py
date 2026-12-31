"""HTTP surface for package provenance coverage by ecosystem."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance

from .logic import provenance_coverage_by_ecosystem

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemCoverage(BaseModel):
    ecosystem: str
    rows: int
    distinct_servers: int
    with_repo_url: int
    repo_url_coverage: float
    with_attestation: int
    attestation_coverage: float
    with_trail: int


class ProvenanceCoverageResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    ecosystems: list[EcosystemCoverage]
    stale_rows_over_30d: int


@router.get("/coverage-by-ecosystem", response_model=ProvenanceCoverageResponse)
def get_coverage_by_ecosystem(
    db: Session = Depends(get_session),
) -> ProvenanceCoverageResponse:
    coverage = provenance_coverage_by_ecosystem(db)
    return ProvenanceCoverageResponse(**coverage)