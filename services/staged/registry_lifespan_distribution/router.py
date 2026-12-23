"""HTTP surface for registry lifespan distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import lifespan_distribution

router = APIRouter(prefix="/api", tags=["registry-lifespan-distribution"])


class LifespanBucket(BaseModel):
    label: str
    count: int


class LifespanSummary(BaseModel):
    servers: int
    never_reseened: int
    p50_days: float
    p90_days: float
    p99_days: float


class LifespanDistributionResponse(BaseModel):
    days: int
    buckets: list[LifespanBucket]
    summary: LifespanSummary
    generated_at: str


@router.get(
    "/registry/lifespan",
    response_model=LifespanDistributionResponse,
)
def get_registry_lifespan_distribution(
    db: Session = Depends(get_session),
    days: int = Query(default=90),
) -> LifespanDistributionResponse:
    bounded_days = max(1, min(3650, days))
    payload = lifespan_distribution(db, bounded_days)
    return LifespanDistributionResponse(**payload)