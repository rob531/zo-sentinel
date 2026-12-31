"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_key_inventory

router = APIRouter(prefix="/api/orgs", tags=["org_user_api_key_inventory_api"])


class UserKeyInventoryResponse(BaseModel):
    email: str
    role: str
    created_at: datetime
    key_count: int


class KeyInventoryResponse(BaseModel):
    org_id: int
    org_name: str
    users: list[UserKeyInventoryResponse]
    total_users: int
    total_keys: int
    oldest_key_age_days: int
    keys_without_label: list[int]


@router.get("/{org_id}/key-inventory", response_model=KeyInventoryResponse)
def get_org_key_inventory(
    org_id: int, db: Session = Depends(get_session)
) -> KeyInventoryResponse:
    return get_key_inventory(db, org_id)