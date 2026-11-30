"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_registry_scan_profile

router = APIRouter(prefix="/api", tags=["registry_scan_count_profile"])


class SourceProfile(BaseModel):
    registry_source: str = Field(..., description="The registry source identifier")
    servers: int = Field(..., description="Total servers for this source")
    never_scanned: int = Field(..., description="Servers with no scans")
    avg_scan_count: float = Field(..., description="Mean scan count")
    scanned_once: int = Field(..., description="Servers scanned exactly once")
    scanned_3plus: int = Field(..., description="Servers scanned three or more times")
    stale_30d: int = Field(..., description="Servers not seen in the last 30 days")
    risk_tiers: dict[str, int] = Field(
        ..., description="Counts of distinct risk tier values"
    )


class ProfileResponse(BaseModel):
    sources: list[SourceProfile] = Field(..., description="Per‑source profiles")
    total_servers: int = Field(..., description="Total servers across all sources")


@router.get("/registry/scan-profile", response_model=ProfileResponse)
def get_scan_profile(db: Session = Depends(get_session)) -> ProfileResponse:
    """Return a profiling summary of registry scan activity."""
    profile_data = get_registry_scan_profile(db)
    return ProfileResponse(**profile_data)