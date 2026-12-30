"""HTTP surface for registry-event remote-host distribution reporting."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import top_hosts

router = APIRouter(prefix="/api/registry-events", tags=["registry-events"])


class TopHost(BaseModel):
    remote_host: str
    events: int
    distinct_servers: int


class TopHostsResponse(BaseModel):
    days: int
    hosts: list[TopHost]
    generated_at: datetime


@router.get("/top-hosts", response_model=TopHostsResponse)
def get_top_hosts(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=1, le=365),
    limit: int = Query(default=25, ge=1, le=200),
) -> TopHostsResponse:
    hosts = top_hosts(db, days=days, limit=limit)
    return TopHostsResponse(
        days=days,
        hosts=[TopHost(**host) for host in hosts],
        generated_at=datetime.now(timezone.utc),
    )