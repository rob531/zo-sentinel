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

from .logic import meta_key_distribution

router = APIRouter(prefix="/api", tags=["server_registry_meta_key_distribution"])


class KeyCount(BaseModel):
    key: str
    count: int


class MetaKeyDistributionResponse(BaseModel):
    server_count: int
    servers_with_meta: int
    meta_coverage_ratio: float
    keys: list[KeyCount]


@router.get("/servers/meta-keys", response_model=MetaKeyDistributionResponse)
def get_meta_key_distribution_endpoint(
    db: Session = Depends(get_session),
) -> MetaKeyDistributionResponse:
    """Return distribution of metadata keys across all server registry entries."""
    result = meta_key_distribution(db)
    return MetaKeyDistributionResponse(**result)