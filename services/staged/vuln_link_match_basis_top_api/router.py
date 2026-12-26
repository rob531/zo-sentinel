"""HTTP surface for vulnerability-link match-basis rankings."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import match_basis_breakdown

router = APIRouter(prefix="/api", tags=["vuln-links"])


class MatchBasisItem(BaseModel):
    match_basis: str
    link_count: int
    server_count: int
    advisory_count: int
    avg_match_confidence: float


class MatchBasisResponse(BaseModel):
    limit: int
    count: int
    bases: list[MatchBasisItem]


@router.get("/vuln/links/match-basis", response_model=MatchBasisResponse)
def get_match_basis_breakdown(
    db: Session = Depends(get_session),
    limit: int = Query(default=10, ge=1, le=50),
) -> MatchBasisResponse:
    bases = match_basis_breakdown(db, limit)
    return MatchBasisResponse(
        limit=limit,
        count=len(bases),
        bases=[MatchBasisItem.model_validate(item) for item in bases],
    )