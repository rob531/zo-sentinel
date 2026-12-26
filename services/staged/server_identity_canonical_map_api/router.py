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

from .logic import canonical_map

router = APIRouter(prefix="/api", tags=["identity"])


class CanonicalMember(BaseModel):
    server_id: str
    canonical_server_id: str
    base_key: str
    identity_key: str
    rule: str
    updated_at: str | None = None


class IdentityClassResponse(BaseModel):
    identity_class: str
    canonical_count: int
    alias_count: int
    members: list[CanonicalMember]


class CanonicalMapResponse(BaseModel):
    classes: list[IdentityClassResponse]
    total_canonical: int
    total_alias: int


@router.get("/identity/canonical-map", response_model=CanonicalMapResponse)
def get_canonical_map(db: Session = Depends(get_session)) -> CanonicalMapResponse:
    return CanonicalMapResponse(**canonical_map(db))