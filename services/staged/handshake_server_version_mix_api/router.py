"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import server_version_distribution

router = APIRouter(prefix="/api/handshake", tags=["handshake"])


class ServerVersionCount(BaseModel):
    server_version: str
    count: int
    distinct_servers: int
    failed_init: int


class ServerVersionsResponse(BaseModel):
    total_readings: int
    unique_versions: int
    versions: list[ServerVersionCount]


@router.get("/server-versions", response_model=ServerVersionsResponse)
def get_server_versions(db: Session = Depends(get_session)) -> ServerVersionsResponse:
    return ServerVersionsResponse(**server_version_distribution(db))