"""HTTP surface for score-dispute resolution latency."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import score_disputes_resolution_latency

router = APIRouter(
    prefix="/api/score-disputes",
    tags=["score-disputes"],
)


class ResolutionLatencyResponse(BaseModel):
    resolved: int
    unresolved: int
    mean_hours: float | None
    median_hours: float | None
    p90_hours: float | None


@router.get("/resolution-latency", response_model=ResolutionLatencyResponse)
def get_resolution_latency(
    db: Session = Depends(get_session),
) -> ResolutionLatencyResponse:
    metrics = score_disputes_resolution_latency(db)
    return ResolutionLatencyResponse(
        resolved=metrics["resolved"],
        unresolved=metrics["unresolved"],
        mean_hours=metrics["mean_hours"],
        median_hours=metrics["median_hours"],
        p90_hours=metrics["p90_hours"],
    )