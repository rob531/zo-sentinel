"""HTTP surface for MCP registry event host-concentration reporting."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import compute_host_concentration

router = APIRouter(prefix="/api", tags=["registry-events"])


class HostConcentrationEntry(BaseModel):
    remote_host: str
    event_count: int
    distinct_server_count: int
    ecosystems: list[str]
    registry_types: list[str]


class HostConcentrationResponse(BaseModel):
    hosts: list[HostConcentrationEntry]
    total_hosts: int
    top_host_share: float
    computed_at: str


@router.get(
    "/registry/events/host-concentration",
    response_model=HostConcentrationResponse,
)
def get_host_concentration(
    top_n: int = 20,
    db: Session = Depends(get_session),
) -> HostConcentrationResponse:
    rows = list(
        db.execute(
            select(
                McpRegistryEvent.server_id,
                McpRegistryEvent.remote_host,
                McpRegistryEvent.remote_path,
                McpRegistryEvent.registry_name,
                McpRegistryEvent.registry_type,
                McpRegistryEvent.ecosystem,
                McpRegistryEvent.published_at,
                McpRegistryEvent.observed_at,
            )
        )
        .mappings()
        .all()
    )
    result = compute_host_concentration([dict(row) for row in rows], top_n=top_n)
    result["computed_at"] = datetime.now(timezone.utc).isoformat()
    return HostConcentrationResponse(**result)