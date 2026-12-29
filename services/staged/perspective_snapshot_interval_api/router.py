"""HTTP surface for perspective snapshot interval reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveSnapshot

try:
    from .logic import get_snapshot_interval_data as _get_snapshot_interval_data
except ImportError:
    try:
        from .logic import get_snapshot_intervals as _get_snapshot_interval_data
    except ImportError:
        from .logic import perspective_snapshot_intervals as _get_snapshot_interval_data

router = APIRouter(
    prefix="/api",
    tags=["perspective_snapshot_interval_api"],
)


class PerspectiveInterval(BaseModel):
    perspective_id: str
    snapshot_count: int
    median_interval_hours: float
    max_interval_hours: float
    last_taken_at: str | None


class SnapshotIntervalsResponse(BaseModel):
    total_snapshots: int
    perspectives: list[PerspectiveInterval]
    stale_perspectives: int


@router.get(
    "/perspectives/snapshot-intervals",
    response_model=SnapshotIntervalsResponse,
)
def get_snapshot_intervals(
    stale_hours: int = Query(default=168, ge=1, le=8760),
    db: Session = Depends(get_session),
) -> SnapshotIntervalsResponse:
    result = _get_snapshot_interval_data(db, stale_hours)
    return SnapshotIntervalsResponse.model_validate(result)