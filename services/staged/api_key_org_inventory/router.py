"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_api_key_inventory

router = APIRouter(prefix="/api", tags=["api-key-org-inventory"])


class OrgInventoryResponse(BaseModel):
    org_id: Any
    org_name: str
    key_count: int
    oldest_created_at: datetime | None = None
    newest_created_at: datetime | None = None
    labels: list[str] = []


class ApiKeyInventoryResponse(BaseModel):
    total_keys: int
    orgs: list[OrgInventoryResponse]


@router.get("/api-keys/inventory", response_model=ApiKeyInventoryResponse)
def get_api_key_inventory_route(
    db: Session = Depends(get_session),
) -> ApiKeyInventoryResponse:
    result = get_api_key_inventory(db)
    org_items = result.get("orgs", []) if isinstance(result, dict) else result

    orgs = [
        OrgInventoryResponse(
            org_id=item["org_id"],
            org_name=item.get("org_name") or "",
            key_count=item.get("key_count", 0),
            oldest_created_at=item.get("oldest_created_at"),
            newest_created_at=item.get("newest_created_at"),
            labels=item.get("labels", item.get("distinct_labels", [])),
        )
        for item in org_items
    ]

    if isinstance(result, dict) and "total_keys" in result:
        total_keys = result["total_keys"]
    else:
        total_keys = sum(item.key_count for item in orgs)

    return ApiKeyInventoryResponse(total_keys=total_keys, orgs=orgs)