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

from .logic import unauth_access_source_mix

router = APIRouter(prefix="/api", tags=["unauth-access"])


class SourceStats(BaseModel):
    servers: int
    rows: int
    by_unauth_access: dict[str, int]


class SourceMixResponse(BaseModel):
    total_servers: int
    total_rows: int
    multi_source_servers: int
    by_source: dict[str, SourceStats]


@router.get(
    "/unauth-access/source-mix",
    response_model=SourceMixResponse,
    summary="Summary of unauthenticated access by source",
)
def get_source_mix(db: Session = Depends(get_session)) -> SourceMixResponse:
    """Delegate to the logic layer and return the aggregated summary."""
    result = unauth_access_source_mix(db)
    return SourceMixResponse(**result)