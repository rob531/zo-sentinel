"""HTTP surface for provenance attestation mix reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance

from .logic import attestation_mix

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class EcosystemAttestationMix(BaseModel):
    ecosystem: str
    rows: int
    distinct_packages: int
    rows_with_attestation: int
    attestation_rate: float
    median_age_days: float


class AttestationMixResponse(BaseModel):
    ecosystems: list[EcosystemAttestationMix]
    total_rows: int


@router.get("/attestation-mix", response_model=AttestationMixResponse)
def get_attestation_mix(
    ecosystem: str | None = None,
    db: Session = Depends(get_session),
) -> AttestationMixResponse:
    result = attestation_mix(db, ecosystem)
    return AttestationMixResponse(**result)