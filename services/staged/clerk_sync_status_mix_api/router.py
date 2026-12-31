"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# The logic layer provides a function that returns the fully‑computed dict.
# Its exact name is part of the service contract; we import it here.
from .logic import clerk_sync_status_mix

router = APIRouter(prefix="/api", tags=["clerk_sync_status_mix"])


class SyncedViaMixItem(BaseModel):
    synced_via: str = Field(..., description="Sync method identifier (or 'none')")
    count: int = Field(..., ge=0, description="Number of users using this method")


class RoleMixItem(BaseModel):
    role: str = Field(..., description="User role")
    count: int = Field(..., ge=0, description="Number of users with this role")


class ClerkSyncStatusMixResponse(BaseModel):
    total_users: int = Field(..., ge=0, description="Total number of users")
    synced_via_mix: list[SyncedViaMixItem]
    with_clerk_id: int = Field(..., ge=0, description="Users having a clerk_id")
    without_clerk_id: int = Field(..., ge=0, description="Users lacking a clerk_id")
    clerk_id_coverage_pct: float = Field(..., ge=0, le=100, description="Percentage of users with clerk_id")
    recent_30d_clerk_coverage_pct: float = Field(..., ge=0, le=100, description="Coverage among users created in last 30 days")
    role_mix: list[RoleMixItem]


@router.get(
    "/orgs/clerk-sync-mix",
    response_model=ClerkSyncStatusMixResponse,
    summary="Identity‑sync status mix for the organisation",
)
def get_clerk_sync_status_mix(db: Session = Depends(get_session)) -> ClerkSyncStatusMixResponse:
    """Return aggregated sync‑status statistics for all users."""
    result = clerk_sync_status_mix(db)
    return ClerkSyncStatusMixResponse(**result)