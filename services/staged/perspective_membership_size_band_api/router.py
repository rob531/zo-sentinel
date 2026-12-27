"""HTTP surface for the perspective membership size band service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import membership_size_band

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class BandCount(BaseModel):
    band: str
    count: int


class PerspectiveMembershipSizeBand(BaseModel):
    perspective_id: int
    name: str
    org_id: int | None
    snapshot_id: int | None
    taken_at: datetime | None
    member_count: int
    band: str
    unseen_event_count: int


class MembershipSizeBandResponse(BaseModel):
    total_perspectives: int
    bands: list[BandCount]
    perspectives: list[PerspectiveMembershipSizeBand]


@router.get("/membership-size-band", response_model=MembershipSizeBandResponse)
def get_membership_size_band(
    db: Session = Depends(get_session),
) -> MembershipSizeBandResponse:
    result = membership_size_band(db)
    return MembershipSizeBandResponse(**result)