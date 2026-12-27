"""HTTP surface for Clerk sync coverage reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User

from .logic import get_clerk_sync_coverage

router = APIRouter(
    prefix="/api/users",
    tags=["users"],
)


class SyncedViaCount(BaseModel):
    source: str
    count: int


class ClerkSyncCoverageResponse(BaseModel):
    total_users: int
    with_clerk_id: int
    with_clerk_synced_via: int
    with_clerk_created_at: int
    without_org_id: int
    synced_via: list[SyncedViaCount]


@router.get(
    "/clerk-sync-coverage",
    response_model=ClerkSyncCoverageResponse,
)
def clerk_sync_coverage(
    db: Session = Depends(get_session),
) -> ClerkSyncCoverageResponse:
    coverage = get_clerk_sync_coverage(db)
    return ClerkSyncCoverageResponse(
        total_users=coverage["total_users"],
        with_clerk_id=coverage["with_clerk_id"],
        with_clerk_synced_via=coverage["with_clerk_synced_via"],
        with_clerk_created_at=coverage["with_clerk_created_at"],
        without_org_id=coverage["without_org_id"],
        synced_via=coverage["synced_via"],
    )