"""router.py -- the service's HTTP surface.

Exposes `router` for spine mounting and delegates data access to logic.py.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import get_remote_host_cardinality as _get_remote_host_cardinality

router = APIRouter(
    prefix="/api/registry-events",
    tags=["registry-events"],
)


@router.get("/remote-host-cardinality")
def get_remote_host_cardinality(
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    return _get_remote_host_cardinality(db)