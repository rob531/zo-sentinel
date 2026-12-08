"""HTTP surface for unauthenticated-access source coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_source_coverage

router = APIRouter(prefix="/api", tags=["unauth-access"])


class SourceCoverageItem(BaseModel):
    source: str
    total: int
    known: int
    unknown: int
    unknown_pct: float
    high_risk_unauth: int


class SourceCoverageResponse(BaseModel):
    sources: list[SourceCoverageItem]
    generated_at: str


@router.get(
    "/unauth-access/source-coverage",
    response_model=SourceCoverageResponse,
)
def get_source_coverage_response(
    db: Session = Depends(get_session),
) -> SourceCoverageResponse:
    result = get_source_coverage(db)
    return SourceCoverageResponse(
        sources=[SourceCoverageItem(**item) for item in result.get("sources", [])],
        generated_at=result.get("generated_at", ""),
    )