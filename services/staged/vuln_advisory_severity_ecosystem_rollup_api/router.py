"""HTTP surface for the vulnerability advisory severity/ecosystem rollup."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_advisory_rollup

router = APIRouter(prefix="/api", tags=["vuln"])


class AdvisoryRollupBucket(BaseModel):
    severity: str
    severity_bucket: str
    ecosystem: str
    advisory_count: int
    linked_servers: int
    avg_match_confidence: float | None


class AdvisoryRollupResponse(BaseModel):
    total_advisories: int
    total_linked_servers: int
    buckets: list[AdvisoryRollupBucket]


@router.get("/vuln/advisory-rollup", response_model=AdvisoryRollupResponse)
def advisory_rollup(
    db: Session = Depends(get_session),
    severity: str | None = Query(default=None),
    ecosystem: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> AdvisoryRollupResponse:
    result = get_advisory_rollup(
        db,
        severity=severity,
        ecosystem=ecosystem,
        limit=limit,
    )
    return AdvisoryRollupResponse(**result)