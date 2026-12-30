"""HTTP surface for handshake snapshot tool-drift reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import snapshot_tool_drift

router = APIRouter(
    prefix="/api/handshake",
    tags=["handshake"],
)


class DriftBucket(BaseModel):
    bucket: str
    count: int


class ServerDrift(BaseModel):
    server_id: str
    handshake_tool_count: int
    snapshot_tool_count: int
    delta: int


class SnapshotToolDriftResponse(BaseModel):
    generated_at: datetime
    buckets: list[DriftBucket]
    total_servers: int
    drift: list[ServerDrift]
    bucket_counts_total: int


@router.get(
    "/snapshot-tool-drift",
    response_model=SnapshotToolDriftResponse,
)
def get_snapshot_tool_drift(
    source: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> SnapshotToolDriftResponse:
    result = snapshot_tool_drift(db, source=source)
    return SnapshotToolDriftResponse.model_validate(result)