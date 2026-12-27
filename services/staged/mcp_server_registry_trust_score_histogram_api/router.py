"""HTTP surface for the MCP server registry trust-score histogram."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_trust_score_histogram

router = APIRouter(prefix="/api", tags=["mcp-server-registry"])


class HistogramBucket(BaseModel):
    bucket: int | str
    label: str
    count: int
    risk_tier_counts: dict[str, int]


class TrustScoreHistogramResponse(BaseModel):
    bucket_size: int
    generated_at: str
    buckets: list[HistogramBucket]
    total_servers: int
    scored_servers: int
    unassessed_servers: int
    never_assessed_servers: int


@router.get(
    "/registry/trust-score-histogram",
    response_model=TrustScoreHistogramResponse,
)
def get_registry_trust_score_histogram(
    db: Session = Depends(get_session),
    bucket_size: int = Query(default=10),
) -> TrustScoreHistogramResponse:
    effective_bucket_size = max(1, min(50, bucket_size))
    return get_trust_score_histogram(db, effective_bucket_size)