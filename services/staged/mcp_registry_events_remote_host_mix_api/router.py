"""HTTP surface for the registry-event remote-host mix service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import remote_host_mix

router = APIRouter(prefix="/api", tags=["registry-events"])


class RemoteHostEntry(BaseModel):
    remote_host: str
    event_count: int
    server_count: int
    package_count: int
    latest_observed_at: datetime | None


class RemoteHostMixResponse(BaseModel):
    generated_at: datetime
    hosts: list[RemoteHostEntry]


@router.get(
    "/registry-events/remote-host-mix",
    response_model=RemoteHostMixResponse,
)
def get_remote_host_mix(
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_session),
) -> RemoteHostMixResponse:
    result: Any = remote_host_mix(db, limit=limit)

    if isinstance(result, dict):
        generated_at = result.get("generated_at") or datetime.now(timezone.utc)
        hosts = result.get("hosts", [])
    else:
        generated_at = datetime.now(timezone.utc)
        hosts = result

    return RemoteHostMixResponse(
        generated_at=generated_at,
        hosts=[RemoteHostEntry.model_validate(host) for host in hosts],
    )