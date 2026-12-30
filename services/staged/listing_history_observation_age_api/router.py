"""HTTP surface for listing-history observation-age buckets."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import observation_age_histogram

router = APIRouter(prefix="/api", tags=["listing-history"])


class ObservationAgeBucket(BaseModel):
    bucket: str
    rows: int
    distinct_servers: int


class ObservationAgeResponse(BaseModel):
    total: int
    buckets: list[ObservationAgeBucket]


@router.get(
    "/listing-history/observation-age",
    response_model=ObservationAgeResponse,
)
def get_observation_age(db: Session = Depends(get_session)) -> ObservationAgeResponse:
    result = observation_age_histogram(db)
    return ObservationAgeResponse(
        total=result["total"],
        buckets=[ObservationAgeBucket(**bucket) for bucket in result["buckets"]],
    )