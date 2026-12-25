"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the tool snapshot coverage API. The real Session is
injected through `Depends(get_session)` and all data access is delegated to
`logic.py`.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import snapshot_coverage

router = APIRouter(prefix="/api", tags=["tools"])


class PerServerToolCount(BaseModel):
    server_id: str
    tool_count: int


class SnapshotCoverageResponse(BaseModel):
    source: str | None
    servers_total: int
    servers_with_tools: int
    servers_without_tools: int
    median_tools_per_server: float
    per_server: list[PerServerToolCount]


@router.get("/tools/snapshot-coverage", response_model=SnapshotCoverageResponse)
def get_snapshot_coverage(
    source: str | None = None,
    db: Session = Depends(get_session),
) -> SnapshotCoverageResponse:
    coverage = snapshot_coverage(db, source=source)
    return SnapshotCoverageResponse(**coverage)