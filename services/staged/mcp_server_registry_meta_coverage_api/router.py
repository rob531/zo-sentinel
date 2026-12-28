"""HTTP surface for registry metadata coverage.

Exposes a read-only endpoint backed by the application database session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_meta_coverage

router = APIRouter(prefix="/api/registry", tags=["registry"])


class SourceCoverage(BaseModel):
    registry_source: str
    servers: int
    with_meta: int
    coverage_ratio: float


class MetaKeyCoverage(BaseModel):
    key: str
    servers: int


class MetaCoverageResponse(BaseModel):
    servers: int
    with_meta: int
    without_meta: int
    malformed_meta: int
    coverage_ratio: float
    by_source: list[SourceCoverage]
    top_meta_keys: list[MetaKeyCoverage]


@router.get("/meta-coverage", response_model=MetaCoverageResponse)
def get_registry_meta_coverage(
    db: Session = Depends(get_session),
) -> MetaCoverageResponse:
    return MetaCoverageResponse(**get_meta_coverage(db))