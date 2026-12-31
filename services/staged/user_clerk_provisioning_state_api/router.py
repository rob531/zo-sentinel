"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for read-only user provisioning state summaries.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_provisioning_state

router = APIRouter(prefix="/api", tags=["users"])


class ProvisioningStateResponse(BaseModel):
    total_users: int
    users_missing_clerk_id: int
    by_role: dict[str, int]
    by_sync_via: dict[str, int]
    by_org: list[dict[str, object]]


@router.get(
    "/users/provisioning-state",
    response_model=ProvisioningStateResponse,
)
def get_users_provisioning_state(
    db: Session = Depends(get_session),
) -> ProvisioningStateResponse:
    return ProvisioningStateResponse(**get_provisioning_state(db))