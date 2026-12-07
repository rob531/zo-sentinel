"""HTTP surface for vulnerability linkage coverage summaries."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import linkage_coverage_summary

router = APIRouter(prefix="/api", tags=["vuln-linkage-coverage"])


class FeedCount(BaseModel):
    feed: str
    links: int


class LinkageCoverageResponse(BaseModel):
    generated_at: str
    total_scored_servers: int
    linked_server_count: int
    unlinked_server_count: int
    linkage_pct: float
    severity_breakdown: dict[str, int]
    low_confidence_link_count: int
    feed_counts: list[FeedCount]


@router.get(
    "/vuln/linkage/coverage",
    response_model=LinkageCoverageResponse,
)
def get_linkage_coverage_summary(
    db: Session = Depends(get_session),
) -> LinkageCoverageResponse:
    summary = linkage_coverage_summary(db)
    payload = dict(summary)
    payload.setdefault("generated_at", datetime.now(timezone.utc).isoformat())
    return LinkageCoverageResponse(**payload)