"""HTTP surface for package provenance coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import coverage_summary

router = APIRouter(prefix="/api", tags=["provenance"])


class EcosystemCoverage(BaseModel):
    ecosystem: str
    count: int
    attested_count: int


class ProvenanceCoverageResponse(BaseModel):
    total: int
    attested: int
    unattested: int
    with_repo_url: int
    orphan_rows: int
    by_ecosystem: list[EcosystemCoverage]


@router.get("/provenance/coverage", response_model=ProvenanceCoverageResponse)
def get_provenance_coverage(
    ecosystem: str | None = None,
    db: Session = Depends(get_session),
) -> ProvenanceCoverageResponse:
    coverage = coverage_summary(db, ecosystem)
    return ProvenanceCoverageResponse(
        total=coverage["total"],
        attested=coverage["attested"],
        unattested=coverage["unattested"],
        with_repo_url=coverage["with_repo_url"],
        orphan_rows=coverage["orphan_rows"],
        by_ecosystem=coverage["by_ecosystem"],
    )