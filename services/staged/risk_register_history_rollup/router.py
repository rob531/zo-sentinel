"""HTTP surface for the risk-register history rollup service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_history

router = APIRouter(prefix="/api/risk-register", tags=["risk-register"])


class HistorySeriesPoint(BaseModel):
    date: str
    tier: str
    count: int


class HistoryTotals(BaseModel):
    tier: str
    count: int


class HistoryResponse(BaseModel):
    days: int
    series: list[HistorySeriesPoint]
    totals: dict[str, int]


@router.get("/history", response_model=HistoryResponse)
def get_history(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> HistoryResponse:
    result = compute_history(db, days)
    return HistoryResponse(
        days=result["days"],
        series=[HistorySeriesPoint(**point) for point in result["series"]],
        totals=result["totals"],
    )