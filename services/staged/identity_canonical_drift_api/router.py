from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import canonical_drift

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassCount(BaseModel):
    identity_class: str
    count: int


class CanonicalDriftResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    drift_rows: int
    distinct_canonical: int
    by_identity_class: list[IdentityClassCount]
    rules: list[str]


@router.get("/server-identity/canonical-drift", response_model=CanonicalDriftResponse)
def get_canonical_drift(db: Session = Depends(get_session)) -> CanonicalDriftResponse:
    report = canonical_drift(db)
    return CanonicalDriftResponse.model_validate(report)