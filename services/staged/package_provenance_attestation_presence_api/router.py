from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import attestation_coverage

router = APIRouter(
    prefix="/api/package-provenance",
    tags=["package-provenance"],
)


class EcosystemCoverage(BaseModel):
    ecosystem: str
    with_attestation: int
    without_attestation: int
    total: int


class AttestationCoverageResponse(BaseModel):
    coverage: list[EcosystemCoverage]
    total_records: int
    generated_at: str


@router.get(
    "/attestation-coverage",
    response_model=AttestationCoverageResponse,
)
def get_attestation_coverage(
    db: Session = Depends(get_session),
    ecosystem: str | None = Query(default=None),
) -> AttestationCoverageResponse:
    result = attestation_coverage(db, ecosystem=ecosystem)
    return AttestationCoverageResponse(**result)