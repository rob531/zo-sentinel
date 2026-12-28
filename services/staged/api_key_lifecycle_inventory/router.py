"""HTTP surface for the API key lifecycle inventory service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import api_key_lifecycle_inventory

router = APIRouter(prefix="/api", tags=["api-key-lifecycle-inventory"])


class OrgInventory(BaseModel):
    org_id: str
    org_name: str
    key_count: int
    oldest_created_at: datetime


class AgeBand(BaseModel):
    band: str
    count: int


class KeyInventory(BaseModel):
    id: str
    org_id: str
    org_name: str
    label: str
    created_at: datetime
    age_days: int


class ApiKeyInventoryResponse(BaseModel):
    total_keys: int
    by_org: list[OrgInventory]
    age_bands: list[AgeBand]
    keys: list[KeyInventory]
    generated_at: datetime


@router.get(
    "/api-keys/inventory",
    response_model=ApiKeyInventoryResponse,
)
def get_api_key_inventory(
    db: Session = Depends(get_session),
) -> ApiKeyInventoryResponse:
    return api_key_lifecycle_inventory(db)