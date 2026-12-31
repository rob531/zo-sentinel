"""HTTP surface for the axis confidence trend API."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import confidence_trend

router = APIRouter(prefix="/api/scores", tags=["scores"])


class ConfidenceTrendPoint(BaseModel):
    date: str
    axis: str
    count: int
    mean_p_top: float
    mean_p_critical: float
    mean_p_danger: float
    escalated: int


class ConfidenceTrendResponse(BaseModel):
    days: int
    generated_at: datetime
    series: list[ConfidenceTrendPoint]


@router.get("/confidence-trend", response_model=ConfidenceTrendResponse)
def get_confidence_trend(
    days: int = Query(default=14, ge=1),
    axis: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> ConfidenceTrendResponse:
    result = confidence_trend(db, days=days, axis=axis)
    return ConfidenceTrendResponse(**result)