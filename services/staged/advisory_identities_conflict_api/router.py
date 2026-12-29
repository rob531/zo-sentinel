"""HTTP surface for advisory identity conflict detection."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import detect_advisory_identity_conflicts

router = APIRouter(prefix="/api", tags=["vuln"])


class ConflictPairResponse(BaseModel):
    advisory_id_a: int
    advisory_id_b: int
    shared_identifiers: list[str]
    severity_a: str | None
    severity_b: str | None


class AdvisoryIdentitiesConflictResponse(BaseModel):
    total_advisories: int
    conflict_pairs: list[ConflictPairResponse]
    conflict_pair_count: int


@router.get(
    "/vuln/advisory-identities-conflict",
    response_model=AdvisoryIdentitiesConflictResponse,
)
def get_advisory_identities_conflict(
    db: Session = Depends(get_session),
) -> AdvisoryIdentitiesConflictResponse:
    result = detect_advisory_identity_conflicts(db)
    return AdvisoryIdentitiesConflictResponse(
        total_advisories=result["total_advisories"],
        conflict_pairs=[ConflictPairResponse(**pair) for pair in result["conflict_pairs"]],
        conflict_pair_count=result["conflict_pair_count"],
    )