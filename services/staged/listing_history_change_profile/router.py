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

from .logic import compute_change_profile

router = APIRouter(prefix="/api", tags=["listing_history_change_profile"])


class LaneCount(BaseModel):
    lane: str
    count: int


class RegistrySourceCount(BaseModel):
    registry_source: str
    count: int


class TopChangedField(BaseModel):
    field: str
    count: int


class ChangeProfileResponse(BaseModel):
    total_observations: int
    distinct_servers: int
    distinct_listing_hashes: int
    by_lane: list[LaneCount]
    by_registry_source: list[RegistrySourceCount]
    top_changed_fields: list[TopChangedField]
    last_7d_observations: int


@router.get(
    "/listing-history/change-profile",
    response_model=ChangeProfileResponse,
)
def get_change_profile(db: Session = Depends(get_session)) -> ChangeProfileResponse:
    result = compute_change_profile(db)
    return ChangeProfileResponse(**result)