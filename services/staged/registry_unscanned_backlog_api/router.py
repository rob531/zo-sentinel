"""router.py -- HTTP surface for the registry_unscanned_backlog_api service.

Thin wrapper that injects a real SQLAlchemy Session via Depends(get_session)
and delegates the heavy lifting to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_unscanned_backlog

router = APIRouter(prefix="/api", tags=["registry_unscanned_backlog"])


class SourceCount(BaseModel):
    registry_source: str
    count: int


class TierCount(BaseModel):
    risk_tier: str
    count: int


class ServerInfo(BaseModel):
    server_id: str
    name: str
    registry_source: str
    risk_tier: str | None = None
    first_seen: str | None = None
    last_scanned: str | None = None
    scan_count: int


class UnscannedBacklogResponse(BaseModel):
    total: int
    by_source: list[SourceCount]
    by_tier: list[TierCount]
    servers: list[ServerInfo]


@router.get(
    "/registry/unscanned-backlog",
    response_model=UnscannedBacklogResponse,
)
def get_unscanned_backlog(
    limit: int = 100,
    db: Session = Depends(get_session),
) -> UnscannedBacklogResponse:
    """Return a backlog of servers that have never been rescanned.

    Args:
        limit: Maximum number of server rows to return.
        db: Injected SQLAlchemy session.

    Returns:
        A structured response describing totals, breakdowns, and server details.
    """
    data = compute_unscanned_backlog(db, limit)
    return UnscannedBacklogResponse(**data)