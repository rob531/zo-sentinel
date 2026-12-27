"""HTTP surface for the perspective snapshot age distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveSnapshot

from .logic import snapshot_age_distribution

router = APIRouter(prefix="/api", tags=["perspectives"])


class AgeBucket(BaseModel):
    bucket: str
    count: int


class PerspectiveSnapshotCount(BaseModel):
    perspective_id: str
    snapshot_count: int
    latest_taken_at: str | None


class SnapshotAgeDistributionResponse(BaseModel):
    snapshots_total: int
    age_buckets: list[AgeBucket]
    per_perspective: list[PerspectiveSnapshotCount]


@router.get(
    "/perspectives/snapshot-age",
    response_model=SnapshotAgeDistributionResponse,
)
def get_snapshot_age_distribution(
    db: Session = Depends(get_session),
) -> SnapshotAgeDistributionResponse:
    result = snapshot_age_distribution(db)
    return SnapshotAgeDistributionResponse(
        snapshots_total=result["snapshots_total"],
        age_buckets=result["age_buckets"],
        per_perspective=result["per_perspective"],
    )