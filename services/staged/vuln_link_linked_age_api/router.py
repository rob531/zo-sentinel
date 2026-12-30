"""HTTP surface for vulnerability link age distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import linked_age_distribution

router = APIRouter(prefix="/api/vuln", tags=["vuln"])


class AgeBucket(BaseModel):
    bucket: str
    count: int


class SeveritySummary(BaseModel):
    severity: str
    links: int
    mean_confidence: float


class LinkedAgeResponse(BaseModel):
    days: int
    buckets: list[AgeBucket]
    by_severity: list[SeveritySummary]
    total_links: int


@router.get("/linked-age", response_model=LinkedAgeResponse)
def get_linked_age(
    days: int = 30,
    db: Session = Depends(get_session),
) -> LinkedAgeResponse:
    return LinkedAgeResponse.model_validate(
        linked_age_distribution(db, days)
    )