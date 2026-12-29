"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting. Injects the real SQLAlchemy Session
via Depends(get_session) and delegates all data processing to logic.py.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_ageing_histogram

router = APIRouter(prefix="/api", tags=["score-disputes"])


class AgeingBucket(BaseModel):
    bucket: str
    count: int


class StatusCount(BaseModel):
    status: str
    count: int


class AgeingHistogramResponse(BaseModel):
    generated_at: str
    total_open: int
    buckets: list[AgeingBucket]
    by_status: list[StatusCount]


@router.get(
    "/disputes/ageing-histogram",
    response_model=AgeingHistogramResponse,
)
def get_disputes_ageing_histogram(
    db: Session = Depends(get_session),
) -> AgeingHistogramResponse:
    result = get_ageing_histogram(db)
    return AgeingHistogramResponse(
        generated_at=str(
            result.get("generated_at")
            or datetime.now(timezone.utc).isoformat()
        ),
        total_open=int(result["total_open"]),
        buckets=[AgeingBucket(**bucket) for bucket in result["buckets"]],
        by_status=[StatusCount(**status) for status in result["by_status"]],
    )