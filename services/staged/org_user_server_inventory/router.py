"""HTTP surface for organization user, API key, and server inventory."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_inventory

router = APIRouter(prefix="/api", tags=["org_user_server_inventory"])


class OrgInventory(BaseModel):
    org_id: int
    org_name: str
    created_at: datetime
    users: int
    api_keys: int
    servers_total: int
    tier_mix: dict[str, int]


class InventoryTotals(BaseModel):
    orgs: int
    users: int
    api_keys: int
    servers: int


class InventoryResponse(BaseModel):
    orgs: list[OrgInventory]
    totals: InventoryTotals


@router.get("/orgs/inventory", response_model=InventoryResponse)
def get_org_user_server_inventory(
    db: Session = Depends(get_session),
) -> InventoryResponse:
    return InventoryResponse.model_validate(get_inventory(db))