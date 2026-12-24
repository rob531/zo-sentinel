"""HTTP surface for vulnerability-link match-basis reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_match_basis_report

router = APIRouter(prefix="/api", tags=["vuln"])


class MatchBasisCount(BaseModel):
    match_basis: str
    count: int


class ConfidenceBucket(BaseModel):
    bucket: str
    count: int


class TopServer(BaseModel):
    server_id: str
    count: int


class MatchBasisReportResponse(BaseModel):
    total: int
    by_match_basis: list[MatchBasisCount]
    confidence_buckets: list[ConfidenceBucket]
    servers_with_links: int
    advisories_with_links: int
    top_servers: list[TopServer]


@router.get(
    "/vuln/links/match-basis",
    response_model=MatchBasisReportResponse,
)
def get_vuln_link_match_basis_report(
    db: Session = Depends(get_session),
) -> MatchBasisReportResponse:
    payload = get_match_basis_report(db)
    return MatchBasisReportResponse(**payload)