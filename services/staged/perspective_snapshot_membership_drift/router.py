from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent, PerspectiveSnapshot

from .logic import snapshot_membership_drift

router = APIRouter(prefix="/api", tags=["perspective-snapshot-membership-drift"])


class SnapshotTransition(BaseModel):
    from_taken_at: datetime
    to_taken_at: datetime
    added: int
    removed: int
    retained: int


class SnapshotDriftResponse(BaseModel):
    perspective_id: str
    snapshot_count: int
    transitions: list[SnapshotTransition]
    latest_members: int
    unacknowledged_events: int
    generated_at: datetime


@router.get(
    "/perspectives/snapshot-drift",
    response_model=SnapshotDriftResponse,
)
def get_snapshot_drift(
    perspective_id: str,
    db: Session = Depends(get_session),
) -> SnapshotDriftResponse:
    result = snapshot_membership_drift(db, perspective_id)
    return SnapshotDriftResponse(**result)