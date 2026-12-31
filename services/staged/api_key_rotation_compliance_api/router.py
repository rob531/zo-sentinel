from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import rotation_compliance

router = APIRouter(prefix="/api/keys", tags=["api-key-rotation-compliance"])


class RotationBuckets(BaseModel):
    fresh: int
    aging: int
    stale: int
    overdue: int


class OrgRotationCompliance(BaseModel):
    org_id: int
    org_name: str
    total_keys: int
    buckets: RotationBuckets
    oldest_key_age_days: int
    compliance_pct: float


class RotationComplianceResponse(BaseModel):
    computed_at: str
    orgs: list[OrgRotationCompliance]


@router.get("/rotation-compliance", response_model=RotationComplianceResponse)
def get_rotation_compliance(db: Session = Depends(get_session)) -> RotationComplianceResponse:
    result = rotation_compliance(db)
    return RotationComplianceResponse(**result)