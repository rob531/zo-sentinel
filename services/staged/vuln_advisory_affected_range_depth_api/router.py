"""HTTP surface for vulnerability advisory affected-range depth metrics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import affected_range_depth

router = APIRouter(prefix="/api/vuln/advisories", tags=["vuln"])


class AffectedRangeBand(BaseModel):
    band: str
    label: str
    count: int


class SeverityAliasCounts(BaseModel):
    severity: str
    advisories: int
    aliases_total: int
    aliases_avg: float


class AffectedRangeDepthResponse(BaseModel):
    affected_range_bands: list[AffectedRangeBand]
    severity_alias_counts: list[SeverityAliasCounts]
    advisories: int


@router.get(
    "/affected-range-depth",
    response_model=AffectedRangeDepthResponse,
)
def get_affected_range_depth(
    db: Session = Depends(get_session),
) -> AffectedRangeDepthResponse:
    return AffectedRangeDepthResponse(**affected_range_depth(db))