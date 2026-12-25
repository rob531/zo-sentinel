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

from .logic import clerk_sync_profile

router = APIRouter(prefix="/api/users", tags=["users"])


class ClerkSyncProfileGroupResponse(BaseModel):
    source: str
    count: int
    missing_clerk_id: int
    has_clerk_created_at: int
    distinct_orgs: int


class ClerkSyncProfileResponse(BaseModel):
    total_users: int
    groups: list[ClerkSyncProfileGroupResponse]


@router.get("/clerk-sync-profile", response_model=ClerkSyncProfileResponse)
def get_clerk_sync_profile(db: Session = Depends(get_session)) -> ClerkSyncProfileResponse:
    return ClerkSyncProfileResponse(**clerk_sync_profile(db))