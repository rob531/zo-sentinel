"""HTTP surface for the perspective event seen-flag distribution service."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_seen_flag_distribution

router = APIRouter(prefix="/api", tags=["perspectives"])


class SeenBucket(BaseModel):
    seen: Literal["seen", "unseen"]
    count: int
    pct: float = Field(ge=0, le=100)


class ChangeTypeCounts(BaseModel):
    change_type: str
    seen: int
    unseen: int
    total: int


class SeenFlagDistributionResponse(BaseModel):
    total: int
    buckets: list[SeenBucket]
    by_change_type: list[ChangeTypeCounts]


@router.get(
    "/perspectives/events/seen-flag-distribution",
    response_model=SeenFlagDistributionResponse,
    status_code=200,
)
def get_seen_flag_distribution_response(
    db: Session = Depends(get_session),
) -> SeenFlagDistributionResponse:
    return get_seen_flag_distribution(db)