"""HTTP surface for perspective membership digests."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_membership_digest

router = APIRouter(prefix="/api", tags=["perspective-membership-digest"])


class TransitionResponse(BaseModel):
    date: datetime
    old_tier: str | None
    new_tier: str | None
    count: int


class MembershipDigestResponse(BaseModel):
    perspective_id: str | int
    name: str
    org_id: str | int | None
    member_count: int
    tier_counts: dict[str, int]
    transitions: list[TransitionResponse]
    last_event_at: datetime | None
    snapshot_count: int


@router.get(
    "/perspectives/{perspective_id}/digest",
    response_model=MembershipDigestResponse,
)
def get_perspective_membership_digest(
    perspective_id: str | int,
    db: Session = Depends(get_session),
) -> MembershipDigestResponse:
    payload = get_membership_digest(db, perspective_id)
    return MembershipDigestResponse.model_validate(payload)