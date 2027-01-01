"""HTTP surface for handshake status failure ratios."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import status_failure_ratio

router = APIRouter(prefix="/api", tags=["handshakes"])


class SourceFailureRatio(BaseModel):
    source: str
    readings: int
    failed: int
    failure_ratio: float
    init_failures: int
    tools_failures: int


class StatusFailureRatioResponse(BaseModel):
    total: int
    by_source: list[SourceFailureRatio]


@router.get(
    "/handshakes/status-failure-ratio",
    response_model=StatusFailureRatioResponse,
)
def get_status_failure_ratio(
    days: int = 7,
    db: Session = Depends(get_session),
) -> StatusFailureRatioResponse:
    payload = status_failure_ratio(db, days=days)
    return StatusFailureRatioResponse(**payload)