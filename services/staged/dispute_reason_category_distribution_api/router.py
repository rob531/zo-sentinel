"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the dispute reason-category distribution endpoint.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_reason_category_distribution

router = APIRouter(
    prefix="/api/disputes",
    tags=["disputes"],
)


class ReasonCategoryBucket(BaseModel):
    reason_category: str
    count: int
    pct: float


class ReasonCategoryDistributionResponse(BaseModel):
    total: int
    buckets: list[ReasonCategoryBucket]


@router.get(
    "/reason-category-distribution",
    response_model=ReasonCategoryDistributionResponse,
)
def get_distribution(
    db: Session = Depends(get_session),
) -> ReasonCategoryDistributionResponse:
    buckets = get_reason_category_distribution(db)
    return ReasonCategoryDistributionResponse(
        total=sum(bucket["count"] for bucket in buckets),
        buckets=[
            ReasonCategoryBucket(
                reason_category=bucket["reason_category"],
                count=bucket["count"],
                pct=bucket["pct"],
            )
            for bucket in buckets
        ],
    )