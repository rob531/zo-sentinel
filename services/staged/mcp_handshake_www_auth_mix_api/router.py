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

from .logic import get_www_auth_mix

router = APIRouter(
    prefix="/api",
    tags=["mcp_handshake_www_auth_mix_api"],
)


class WwwAuthBucket(BaseModel):
    bucket: str
    count: int
    pct: float


class WwwAuthMixResponse(BaseModel):
    days: int
    total_handshakes: int
    buckets: list[WwwAuthBucket]
    init_failures: int
    tools_failures: int


@router.get(
    "/handshake/www-auth-mix",
    response_model=WwwAuthMixResponse,
)
def get_handshake_www_auth_mix(
    days: int = Query(30, ge=1),
    limit: int = Query(20, ge=1),
    db: Session = Depends(get_session),
) -> WwwAuthMixResponse:
    return get_www_auth_mix(db, days=days, limit=limit)