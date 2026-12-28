"""HTTP surface for the perspective event-seen backlog service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective, PerspectiveEvent

from .logic import get_event_backlog

router = APIRouter(prefix="/api", tags=["perspective-event-seen-backlog"])


class PerspectiveEventBacklogEntry(BaseModel):
    perspective_id: int
    name: str
    total: int
    unseen: int


class PerspectiveEventChangeTypeEntry(BaseModel):
    change_type: str
    count: int


class PerspectiveEventSeenBacklogResponse(BaseModel):
    total_events: int
    unseen_count: int
    seen_count: int
    by_perspective: list[PerspectiveEventBacklogEntry]
    by_change_type: list[PerspectiveEventChangeTypeEntry]
    oldest_unseen_created_at: datetime | None
    generated_at: datetime


@router.get(
    "/perspectives/event-backlog",
    response_model=PerspectiveEventSeenBacklogResponse,
)
def get_perspective_event_seen_backlog(
    perspective_id: int | None = None,
    db: Session = Depends(get_session),
) -> PerspectiveEventSeenBacklogResponse:
    return get_event_backlog(db, perspective_id=perspective_id)