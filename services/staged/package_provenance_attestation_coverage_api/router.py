from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import attestation_coverage

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


@router.get("/attestation-coverage")
def get_attestation_coverage(db: Session = Depends(get_session)) -> dict:
    return attestation_coverage(db)