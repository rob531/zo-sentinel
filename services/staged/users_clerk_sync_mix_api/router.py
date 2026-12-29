"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_users_clerk_sync_mix

router = APIRouter(prefix="/api/users/clerk-sync-mix", tags=["users"])


class RoleCount(BaseModel):
    role: str
    count: int


class SyncedViaCount(BaseModel):
    source: str
    count: int


class ClerkSyncMixResponse(BaseModel):
    total_users: int
    roles: list[RoleCount]
    synced_via: list[SyncedViaCount]
    missing_clerk_id: int
    missing_clerk_created_at: int
    clerk_after_created_at: int


@router.get("", response_model=ClerkSyncMixResponse)
def get_clerk_sync_mix(
    db: Session = Depends(get_session),
) -> ClerkSyncMixResponse:
    return get_users_clerk_sync_mix(db)