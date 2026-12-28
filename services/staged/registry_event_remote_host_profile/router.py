"""HTTP surface for the registry-event remote-host distribution profile."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import remote_host_profile

router = APIRouter(prefix="/api/registry-events", tags=["registry-events"])


class RemoteHostProfile(BaseModel):
    remote_host: str
    events: int
    servers: int
    ecosystems: int
    packages: int


class RegistryEventRemoteHostProfileResponse(BaseModel):
    days: int
    total_events: int
    hosts: list[RemoteHostProfile]


@router.get(
    "/remote-hosts",
    response_model=RegistryEventRemoteHostProfileResponse,
)
def get_remote_host_profile(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> RegistryEventRemoteHostProfileResponse:
    profile = remote_host_profile(db, days=days)
    hosts = [RemoteHostProfile(**host) for host in profile["hosts"]]
    return RegistryEventRemoteHostProfileResponse(
        days=days,
        total_events=profile.get(
            "total_events",
            sum(host.events for host in hosts),
        ),
        hosts=hosts,
    )