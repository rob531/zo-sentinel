"""HTTP surface for perspective snapshot membership-depth reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_snapshot_membership_depth

router = APIRouter(prefix="/api", tags=["perspective-snapshot-membership-depth"])


class PerspectiveMembershipDepth(BaseModel):
    perspective_id: int
    name: str
    snapshot_count: int
    latest_taken_at: datetime
    latest_member_count: int
    min_member_count: int
    max_member_count: int


class PerspectiveMembershipDepthResponse(BaseModel):
    perspectives: list[PerspectiveMembershipDepth]


@router.get(
    "/perspectives/snapshot/membership-depth",
    response_model=PerspectiveMembershipDepthResponse,
)
def get_perspective_snapshot_membership_depth(
    db: Session = Depends(get_session),
) -> PerspectiveMembershipDepthResponse:
    perspectives = perspective_snapshot_membership_depth(db)
    return PerspectiveMembershipDepthResponse(perspectives=perspectives)