"""HTTP surface for canonical identity drift reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import canonical_identity_drift

router = APIRouter(prefix="/api", tags=["identity"])


class CanonicalServerCount(BaseModel):
    canonical_server_id: str
    members: int


class IdentityClassDrift(BaseModel):
    identity_class: str
    rows: int
    drifted_rows: int
    distinct_canonical: int
    top_canonical: list[CanonicalServerCount]


class CanonicalIdentityDriftResponse(BaseModel):
    generated_at: str
    classes: list[IdentityClassDrift]
    total_drifted_rows: int


@router.get(
    "/identity/canonical-drift",
    response_model=CanonicalIdentityDriftResponse,
)
def get_canonical_identity_drift(
    db: Session = Depends(get_session),
) -> CanonicalIdentityDriftResponse:
    return canonical_identity_drift(db)