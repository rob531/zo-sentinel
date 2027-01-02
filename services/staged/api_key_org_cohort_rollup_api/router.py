"""HTTP surface for the API-key organisation inventory service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_org_cohort_rollup

router = APIRouter(prefix="/api", tags=["api-key-org-cohort-rollup"])


class OrgInventoryItem(BaseModel):
    org_id: str
    org_name: str | None
    key_count: int
    oldest_key_age_days: int
    newest_key_age_days: int


class OrgWithoutKeys(BaseModel):
    org_id: str
    org_name: str


class OrgInventoryResponse(BaseModel):
    orgs: list[OrgInventoryItem]
    orgs_with_zero_keys: list[OrgWithoutKeys]
    total_keys: int


@router.get("/api-keys/org-inventory", response_model=OrgInventoryResponse)
def get_org_inventory(
    db: Session = Depends(get_session),
) -> OrgInventoryResponse:
    return api_key_org_cohort_rollup(db)