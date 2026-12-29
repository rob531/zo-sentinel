"""HTTP surface for organisation member and API-key inventory."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_org_member_key_inventory

router = APIRouter(prefix="/api/orgs", tags=["orgs"])


class OrgMemberKeyInventoryItem(BaseModel):
    org_id: str
    org_name: str
    user_count: int
    api_key_count: int
    roles: dict[str, int]
    orgs_with_no_users: int
    orgs_with_no_keys: int


class OrgMemberKeyInventoryTotals(BaseModel):
    orgs: int
    users: int
    api_keys: int


class OrgMemberKeyInventoryResponse(BaseModel):
    orgs: list[OrgMemberKeyInventoryItem]
    totals: OrgMemberKeyInventoryTotals


@router.get(
    "/member-key-inventory",
    response_model=OrgMemberKeyInventoryResponse,
)
def get_org_member_key_inventory(
    db: Session = Depends(get_session),
) -> OrgMemberKeyInventoryResponse:
    result = compute_org_member_key_inventory(db)
    return OrgMemberKeyInventoryResponse(**result)