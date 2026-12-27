from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_snapshot_lag

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class PerspectiveSnapshotLag(BaseModel):
    perspective_id: int
    name: str
    latest_taken_at: datetime | None
    age_hours: float | None
    band: str
    stale: bool


class SnapshotLagResponse(BaseModel):
    days: int
    perspectives: list[PerspectiveSnapshotLag]


@router.get("/snapshot-lag", response_model=SnapshotLagResponse)
def get_perspective_snapshot_lag(
    db: Session = Depends(get_session),
    days: int = Query(default=7, ge=1),
) -> SnapshotLagResponse:
    result = get_snapshot_lag(db, days)
    return SnapshotLagResponse(
        days=result["days"],
        perspectives=[PerspectiveSnapshotLag(**item) for item in result["perspectives"]],
    )