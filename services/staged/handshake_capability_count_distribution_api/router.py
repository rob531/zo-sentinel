"""HTTP surface for the handshake capability-count distribution API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_capability_count_distribution

router = APIRouter(prefix="/api", tags=["handshake"])


class CapabilityCountBucket(BaseModel):
    capability_count: int
    readings: int
    servers: int


class CapabilityCountDistributionResponse(BaseModel):
    total_rows: int
    buckets: list[CapabilityCountBucket]
    max_capability_count: int


@router.get(
    "/handshake/capability-count-distribution",
    response_model=CapabilityCountDistributionResponse,
)
def get_capability_count_distribution_response(
    db: Session = Depends(get_session),
) -> CapabilityCountDistributionResponse:
    return CapabilityCountDistributionResponse(
        **get_capability_count_distribution(db)
    )