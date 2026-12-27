"""HTTP surface for published vulnerability advisory monthly counts."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import published_monthly_counts

router = APIRouter(
    prefix="/api/vuln/advisories",
    tags=["vuln-advisories"],
)


class PublishedMonthlyPoint(BaseModel):
    month: str
    count: int
    by_severity: dict[str, int]


class PublishedMonthlyResponse(BaseModel):
    months: int
    series: list[PublishedMonthlyPoint]
    generated_at: datetime


@router.get("/published-monthly", response_model=PublishedMonthlyResponse)
def get_published_monthly(
    months: int = Query(12, ge=1, le=120),
    db: Session = Depends(get_session),
) -> PublishedMonthlyResponse:
    result = published_monthly_counts(db, months)
    return PublishedMonthlyResponse(**result)