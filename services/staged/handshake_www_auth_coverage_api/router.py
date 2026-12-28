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

from .logic import www_auth_coverage

router = APIRouter(prefix="/api/handshake/www-auth-coverage", tags=["handshake"])


class DateCoverage(BaseModel):
    read_date: str
    with_www_auth: int
    without_www_auth: int
    total: int
    distinct_sources: int


class WwwAuthCoverageResponse(BaseModel):
    dates: list[DateCoverage]


@router.get("", response_model=WwwAuthCoverageResponse)
def get_www_auth_coverage(
    db: Session = Depends(get_session),
) -> WwwAuthCoverageResponse:
    coverage = www_auth_coverage(db)
    if isinstance(coverage, dict):
        coverage = coverage.get("dates", [])
    return WwwAuthCoverageResponse(dates=coverage)