"""HTTP surface for the perspective membership profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import membership_profile

router = APIRouter(prefix="/api", tags=["perspectives"])


class PerspectiveMembershipProfile(BaseModel):
    perspective_id: int
    name: str
    snapshot_count: int
    latest_membership_size: int
    previous_membership_size: int | None
    delta: int | None


class PerspectiveMembershipProfileResponse(BaseModel):
    perspectives: list[PerspectiveMembershipProfile]


@router.get(
    "/perspectives/membership-profile",
    response_model=PerspectiveMembershipProfileResponse,
)
def get_perspective_membership_profile(
    db: Session = Depends(get_session),
) -> PerspectiveMembershipProfileResponse:
    result = membership_profile(db)
    if isinstance(result, dict):
        return PerspectiveMembershipProfileResponse(**result)
    return PerspectiveMembershipProfileResponse(perspectives=result)