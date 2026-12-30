"""router.py -- the tenant roster API's HTTP surface.

Exposes `router` for mounting, injects the real database session, and delegates
inventory queries to the service logic.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org, User

from .logic import get_tenant_roster, get_tenant_users

router = APIRouter(prefix="/api", tags=["tenant-roster"])


def _mask_key_hash(value: Any) -> str:
    """Return a non-sensitive representation of an API key hash."""
    if value is None:
        return ""
    text = str(value)
    if text.endswith("..."):
        return text
    return f"{text[:6]}..."


@router.get("/tenant/roster")
def tenant_roster(db: Session = Depends(get_session)) -> dict[str, Any]:
    return get_tenant_roster(db)


@router.get("/tenants/{org_id}/users")
def tenant_users(org_id: str, db: Session = Depends(get_session)) -> dict[str, Any]:
    payload = get_tenant_users(db, org_id)

    keys = payload.get("keys", [])
    for key in keys:
        if isinstance(key, dict) and "key_hash" in key:
            key["key_hash"] = _mask_key_hash(key["key_hash"])

    return payload