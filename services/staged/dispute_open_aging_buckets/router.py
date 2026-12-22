"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, List, Dict

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_open_aging_buckets


router = APIRouter(prefix="/api", tags=["dispute_open_aging_buckets"])


class Bucket(BaseModel):
    bucket: str
    count: int


class OpenAgingResponse(BaseModel):
    open_total: int
    buckets: List[Bucket]
    by_proposed_tier: Dict[str, int]


@router.get(
    "/disputes/open-aging-buckets",
    response_model=OpenAgingResponse,
    summary="Open dispute age distribution",
)
def get_open_aging_buckets(
    now: Optional[str] = Query(
        None,
        description="Current time as ISO‑8601 string; defaults to UTC now if omitted",
    ),
    db: Session = Depends(get_session),
) -> OpenAgingResponse:
    """Return total open disputes, bucketed by age and by proposed risk tier."""
    if now:
        try:
            now_dt = datetime.fromisoformat(now)
        except Exception:
            now_dt = datetime.now(timezone.utc)
    else:
        now_dt = datetime.now(timezone.utc)

    result = compute_open_aging_buckets(db, now_dt)

    # `result` is expected to be a dict with keys matching OpenAgingResponse fields
    return OpenAgingResponse(**result)