"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity

from .logic import update_staleness

router = APIRouter(prefix="/api/server-identity", tags=["server-identity"])


class StalenessBucket(BaseModel):
    bucket: str
    count: int


class UpdateStalenessResponse(BaseModel):
    total_rows: int
    buckets: list[StalenessBucket]
    recanonicalised: int
    distinct_rules: int
    oldest_updated_at: datetime | None


@router.get("/update-staleness", response_model=UpdateStalenessResponse)
def get_update_staleness(db: Session = Depends(get_session)) -> UpdateStalenessResponse:
    return UpdateStalenessResponse(**update_staleness(db))