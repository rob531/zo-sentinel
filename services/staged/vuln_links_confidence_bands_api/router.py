"""HTTP surface for vulnerability-link confidence-band analytics."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink  # noqa: F401

from .logic import confidence_bands

router = APIRouter(prefix="/api", tags=["vuln-links"])


class ConfidenceBand(BaseModel):
    band: str
    min: float | None
    max: float | None
    links: int
    servers: int
    advisories: int


class ConfidenceBandsResponse(BaseModel):
    total_links: int
    bands: list[ConfidenceBand]
    min_confidence: float | None
    max_confidence: float | None
    avg_confidence: float | None
    null_count: int


@router.get(
    "/vuln/links/confidence-bands",
    response_model=ConfidenceBandsResponse,
)
def get_confidence_bands(
    db: Session = Depends(get_session),
) -> ConfidenceBandsResponse:
    result = confidence_bands(db)
    return ConfidenceBandsResponse(**result)