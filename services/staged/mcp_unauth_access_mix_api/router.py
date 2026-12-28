"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the API spine. The route is thin: it injects the
application session and delegates the data access to logic.py.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_unauth_access_mix as _get_unauth_access_mix
except ImportError:
    try:
        from .logic import unauth_access_mix as _get_unauth_access_mix
    except ImportError:
        from .logic import unauth_access_breakdown as _get_unauth_access_mix

router = APIRouter(prefix="/api", tags=["mcp"])


class AccessBucket(BaseModel):
    unauth_access: str
    servers: int
    rows: int


class SourceBucket(BaseModel):
    source: str
    servers: int
    rows: int


class UnauthAccessMixResponse(BaseModel):
    days: int
    by_access: list[AccessBucket]
    by_source: list[SourceBucket]


def _as_list(value: Any, key: str) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        value = value.get(key, [])
    return list(value or [])


@router.get("/unauth/mix", response_model=UnauthAccessMixResponse)
def get_unauth_mix(
    days: int = 90,
    db: Session = Depends(get_session),
) -> UnauthAccessMixResponse:
    result = _get_unauth_access_mix(db, days)

    if isinstance(result, dict):
        by_access = _as_list(result, "by_access")
        by_source = _as_list(result, "by_source")
    else:
        by_access = _as_list(result.by_access, "by_access")
        by_source = _as_list(result.by_source, "by_source")

    return UnauthAccessMixResponse(
        days=days,
        by_access=[AccessBucket(**bucket) for bucket in by_access],
        by_source=[SourceBucket(**bucket) for bucket in by_source],
    )