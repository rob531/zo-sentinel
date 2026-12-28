"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_refresh_profile

router = APIRouter(prefix="/api", tags=["threat_intel_source_refresh_profile"])


class SourceInfo(BaseModel):
    source: str
    rows: int
    indicator_types: int
    pulses: int
    has_aggregator: bool
    latest_fetched_at: Optional[str] = None


class SourceRefreshProfileResponse(BaseModel):
    sources: List[SourceInfo]
    source_count: int


@router.get(
    "/threat-intel/source-refresh-profile",
    response_model=SourceRefreshProfileResponse,
)
def get_source_refresh_profile(
    db: Session = Depends(get_session),
) -> SourceRefreshProfileResponse:
    data = source_refresh_profile(db)
    return SourceRefreshProfileResponse(**data)