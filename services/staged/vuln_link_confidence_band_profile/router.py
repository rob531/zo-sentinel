"""HTTP surface for vulnerability-link confidence band profiling."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import confidence_band_profile

router = APIRouter(prefix="/api", tags=["vuln-link-confidence-band-profile"])


class ConfidenceBand(BaseModel):
    band: str
    link_count: int
    server_count: int
    pct: float


class MatchBasisBreakdown(BaseModel):
    match_basis: str
    link_count: int


class ConfidenceBandProfileResponse(BaseModel):
    total_links: int
    servers_covered: int
    bands: list[ConfidenceBand]
    basis_breakdown: list[MatchBasisBreakdown]


@router.get(
    "/vuln/links/confidence-bands",
    response_model=ConfidenceBandProfileResponse,
)
def get_confidence_band_profile(
    db: Session = Depends(get_session),
) -> ConfidenceBandProfileResponse:
    return ConfidenceBandProfileResponse.model_validate(confidence_band_profile(db))