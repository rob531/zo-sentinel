"""HTTP surface for the axis score p-top histogram service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_score_p_top_histogram

router = APIRouter(prefix="/api/axis", tags=["axis"])


class HistogramBucket(BaseModel):
    bucket: str
    count: int


class HistogramResponse(BaseModel):
    axis_name: str
    buckets: list[HistogramBucket]
    total: int


@router.get("/p-top-histogram", response_model=HistogramResponse)
def get_p_top_histogram(
    axis_name: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> HistogramResponse:
    return axis_score_p_top_histogram(db, axis_name)