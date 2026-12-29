"""HTTP surface for tool snapshot source coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_coverage

router = APIRouter(
    prefix="/api",
    tags=["tool-snapshot-source-coverage"],
)


class SourceCoverage(BaseModel):
    source: str
    rows: int
    servers: int
    tools: int
    first_observed_at: str
    last_observed_at: str


class SourceCoverageResponse(BaseModel):
    sources: list[SourceCoverage]
    total_sources: int
    total_rows: int


@router.get(
    "/tools/snapshots/source-coverage",
    response_model=SourceCoverageResponse,
)
def get_source_coverage(
    db: Session = Depends(get_session),
) -> SourceCoverageResponse:
    return SourceCoverageResponse(**source_coverage(db))