"""HTTP surface for unauthenticated-access host concentration rankings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import host_concentration

router = APIRouter(prefix="/api", tags=["unauth-access"])


class HostConcentrationEntry(BaseModel):
    host: str
    server_count: int
    unauth_rows: int
    sample_url: str


class HostConcentrationResponse(BaseModel):
    total_rows: int
    hosts: list[HostConcentrationEntry]
    hosts_with_multiple_servers: int


@router.get(
    "/unauth-access/host-concentration",
    response_model=HostConcentrationResponse,
)
def get_host_concentration(
    db: Session = Depends(get_session),
    limit: int = Query(25, ge=1, le=200),
) -> HostConcentrationResponse:
    return host_concentration(db, limit=limit)