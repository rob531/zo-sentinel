"""HTTP surface for perspective event seen-ratio reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import perspective_event_seen_ratio

router = APIRouter(prefix="/api", tags=["perspectives"])


class ChangeTypeCounts(BaseModel):
    total: int
    seen: int


class PerspectiveSeenRatio(BaseModel):
    perspective_id: str
    total_events: int
    seen_events: int
    unseen_events: int
    seen_ratio_pct: float
    by_change_type: dict[str, ChangeTypeCounts]


class OverallSeenRatio(BaseModel):
    total_events: int
    seen_events: int
    unseen_events: int
    seen_ratio_pct: float


class EventSeenRatioResponse(BaseModel):
    overall: OverallSeenRatio
    perspectives: list[PerspectiveSeenRatio]
    change_type_totals: dict[str, int]


@router.get(
    "/perspectives/event-seen-ratio",
    response_model=EventSeenRatioResponse,
)
def get_event_seen_ratio(
    perspective_id: str | None = None,
    db: Session = Depends(get_session),
) -> EventSeenRatioResponse:
    return perspective_event_seen_ratio(db, perspective_id)