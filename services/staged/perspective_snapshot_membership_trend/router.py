"""HTTP surface for perspective snapshot membership trend."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_snapshot_membership_trend

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class PerspectiveSnapshotTrendItem(BaseModel):
    perspective_id: str
    name: str | None
    snapshot_count: int
    first_taken_at: str | None
    last_taken_at: str | None
    latest_membership_size: int
    avg_membership_size: float


class PerspectiveSnapshotTrendResponse(BaseModel):
    perspectives: list[PerspectiveSnapshotTrendItem]
    total_snapshots: int


@router.get(
    "/snapshot-trend",
    response_model=PerspectiveSnapshotTrendResponse,
)
def get_snapshot_trend(
    db: Session = Depends(get_session),
) -> PerspectiveSnapshotTrendResponse:
    result = perspective_snapshot_membership_trend(db)
    return PerspectiveSnapshotTrendResponse(**result)