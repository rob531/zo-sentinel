"""router.py -- HTTP surface for attestation_coverage_by_source.

Thin wrapper that injects a real DB session via Depends(get_session) and
delegates the heavy lifting to the service's logic layer.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import read_attestation_coverage

router = APIRouter(prefix="/api", tags=["attestation_coverage_by_source"])


class ByTypeItem(BaseModel):
    attestation_type: str = Field(..., description="Attestation type")
    count: int = Field(..., description="Number of attestations of this type")


class BySourceItem(BaseModel):
    registry_source: str = Field(..., description="Source of the server registry")
    count: int = Field(..., description="Total attestations from this source")
    attested: int = Field(..., description="Number of servers with at least one attestation from this source")


class CoverageResponse(BaseModel):
    total: int = Field(..., description="Total number of attestation rows")
    covered_servers: int = Field(..., description="Number of distinct servers with attestations")
    coverage_ratio: float = Field(..., description="Ratio of covered servers to total servers")
    by_type: list[ByTypeItem] = Field(..., description="Attestation counts broken down by type")
    by_source: list[BySourceItem] = Field(..., description="Attestation counts broken down by registry source")


@router.get(
    "/attestations/coverage",
    response_model=CoverageResponse,
    summary="Attestation coverage reporting",
)
def get_attestation_coverage(
    db: Session = Depends(get_session),
    days: int = Query(30, ge=1, description="Restrict by issued_at to the last N days for the by_type block"),
) -> CoverageResponse:
    """
    Return a coverage report for attestations.

    The underlying logic performs the necessary joins and aggregations,
    returning a plain dict that matches the CoverageResponse schema.
    """
    data = read_attestation_coverage(db, days=days)
    return CoverageResponse(**data)