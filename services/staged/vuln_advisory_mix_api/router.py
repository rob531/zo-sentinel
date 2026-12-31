"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_mix_summary

router = APIRouter(prefix="/api/vuln/advisory-mix", tags=["vuln-advisory-mix"])


class SeverityCount(BaseModel):
    severity: str | None
    count: int
    newest_published_at: str | None


class EcosystemCount(BaseModel):
    ecosystem: str | None
    count: int
    newest_published_at: str | None


class FeedCount(BaseModel):
    feed: str
    count: int


class SeverityMatrixCount(BaseModel):
    ecosystem: str | None
    severity: str | None
    count: int


class AdvisoryMixResponse(BaseModel):
    total_advisories: int
    by_severity: list[SeverityCount]
    by_ecosystem: list[EcosystemCount]
    by_feed: list[FeedCount]
    newest_published_at: str | None
    oldest_published_at: str | None
    severity_matrix: list[SeverityMatrixCount]


@router.get("", response_model=AdvisoryMixResponse)
def get_advisory_mix(
    db: Session = Depends(get_session),
    ecosystem: str | None = Query(default=None),
    since_days: int | None = Query(default=None, ge=0),
) -> AdvisoryMixResponse:
    return advisory_mix_summary(
        db,
        ecosystem=ecosystem,
        since_days=since_days,
    )