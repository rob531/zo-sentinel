from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import observed_at_lag_by_source

router = APIRouter(
    prefix="/api/listing-history",
    tags=["listing-history"],
)


class ObservedAtLagBucket(BaseModel):
    registry_source: str
    band: str
    count: int


class ObservedAtLagResponse(BaseModel):
    days: int
    by_source: list[ObservedAtLagBucket]


@router.get("/observed-at-lag", response_model=ObservedAtLagResponse)
def get_observed_at_lag(
    days: int = 30,
    db: Session = Depends(get_session),
) -> ObservedAtLagResponse:
    rows = observed_at_lag_by_source(db, days)
    return ObservedAtLagResponse(days=days, by_source=rows)