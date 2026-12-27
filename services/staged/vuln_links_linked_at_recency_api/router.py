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
from app.models import VulnAdvisory, VulnLink

from .logic import get_link_recency

router = APIRouter(prefix="/api", tags=["vuln-links-recency"])


class LinkRecencyPoint(BaseModel):
    date: str
    count: int
    high_confidence: int


class SeverityCount(BaseModel):
    severity: str
    count: int


class MatchBasisCount(BaseModel):
    match_basis: str
    count: int


class LinkRecencyResponse(BaseModel):
    days: int
    total_links: int
    series: list[LinkRecencyPoint]
    by_severity: list[SeverityCount]
    by_match_basis: list[MatchBasisCount]


@router.get("/vuln/links/recency", response_model=LinkRecencyResponse)
def get_vuln_link_recency(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> LinkRecencyResponse:
    payload = get_link_recency(db, days=days)
    return LinkRecencyResponse.model_validate(payload)