"""HTTP surface for verdict staleness analytics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import compute_verdict_staleness

router = APIRouter(prefix="/api/verdict/staleness", tags=["verdict-staleness"])


class StalenessBucket(BaseModel):
    verdict: str
    band: str
    count: int


class VerdictStalenessResponse(BaseModel):
    days: int
    generated_at: datetime
    buckets: list[StalenessBucket]
    never_assessed: int
    total_servers: int


@router.get("", response_model=VerdictStalenessResponse)
def get_verdict_staleness(
    db: Session = Depends(get_session),
    days: int = Query(default=30, ge=0),
) -> VerdictStalenessResponse:
    return VerdictStalenessResponse(**compute_verdict_staleness(db, days))