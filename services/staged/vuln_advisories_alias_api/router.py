"""HTTP surface for the vulnerability advisory alias coverage API."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import alias_coverage_report

router = APIRouter(prefix="/api/vuln/advisories", tags=["vuln-advisories"])


class AliasFrequency(BaseModel):
    alias: str
    count: int


class FeedAliasCoverage(BaseModel):
    feed: str
    advisories: int
    with_aliases: int
    with_identities: int
    alias_coverage_pct: float
    avg_aliases: float
    top_aliases: list[AliasFrequency]


class AliasCoverageResponse(BaseModel):
    feeds: list[FeedAliasCoverage]
    total_advisories: int


@router.get("/aliases", response_model=AliasCoverageResponse)
def get_alias_coverage(
    feed: str | None = None,
    severity: str | None = None,
    db: Session = Depends(get_session),
) -> AliasCoverageResponse:
    return alias_coverage_report(db, feed=feed, severity=severity)