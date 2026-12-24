"""HTTP surface for the organization tenant inventory profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tenant_inventory_profile

router = APIRouter(prefix="/api", tags=["orgs"])


class OrgInventoryProfile(BaseModel):
    org_id: str
    name: str
    users: int
    api_keys: int
    admins: int
    servers: int
    days_since_created: int


class InventoryTotals(BaseModel):
    orgs: int
    users: int
    api_keys: int


class TenantInventoryProfileResponse(BaseModel):
    orgs: list[OrgInventoryProfile]
    totals: InventoryTotals


@router.get(
    "/orgs/tenant-inventory-profile",
    response_model=TenantInventoryProfileResponse,
)
def get_tenant_inventory_profile(
    db: Session = Depends(get_session),
) -> TenantInventoryProfileResponse:
    profile = tenant_inventory_profile(db)
    return TenantInventoryProfileResponse(**profile)