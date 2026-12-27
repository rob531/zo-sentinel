"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import event_remote_host_mix

router = APIRouter(prefix="/api/registry", tags=["registry"])


class RemoteHostCount(BaseModel):
    remote_host: str
    event_count: int
    server_count: int


class EventRemoteHostMixResponse(BaseModel):
    hosts: list[RemoteHostCount]
    distinct_hosts: int
    null_host_events: int
    total_events: int
    generated_at: str


@router.get(
    "/event-remote-host-mix",
    response_model=EventRemoteHostMixResponse,
)
def get_event_remote_host_mix(
    top: int = Query(default=20, ge=1),
    db: Session = Depends(get_session),
) -> EventRemoteHostMixResponse:
    result = event_remote_host_mix(db, top)
    return EventRemoteHostMixResponse.model_validate(result)