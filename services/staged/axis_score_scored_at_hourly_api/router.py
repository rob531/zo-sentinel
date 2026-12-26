"""HTTP surface for scored-at-hourly axis score analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import scored_at_hourly

router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class HourlyCount(BaseModel):
    date: str
    hour: int
    count: int


class ScoredAtHourlyResponse(BaseModel):
    days: int
    series: list[HourlyCount]
    totals_by_axis: dict[str, int]


@router.get("/scored-at-hourly", response_model=ScoredAtHourlyResponse)
def get_scored_at_hourly(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=1),
) -> ScoredAtHourlyResponse:
    payload = scored_at_hourly(db, days)
    return ScoredAtHourlyResponse.model_validate(payload)