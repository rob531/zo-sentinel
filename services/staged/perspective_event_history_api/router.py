"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the service's logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_perspective_event_history

router = APIRouter(prefix="/api/perspectives/events", tags=["perspective_event_history"])


class Event(BaseModel):
    id: int
    server_id: int
    change_type: str
    old_tier: int | None = None
    new_tier: int | None = None
    seen: bool
    created_at: str = Field(..., description="ISO‑8601 timestamp")


class HistoryResponse(BaseModel):
    perspective_id: int
    name: str
    days: int
    total: int
    events: list[Event]


@router.get(
    "/history",
    response_model=HistoryResponse,
    summary="Get perspective event history",
    description=(
        "Returns the timeline of tier‑change events for a given perspective, "
        "limited to the most recent *days* days."
    ),
)
def get_history(
    perspective_id: int = Query(..., description="ID of the perspective"),
    days: int = Query(30, ge=1, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> HistoryResponse:
    """
    Retrieve perspective event history.

    Delegates to :func:`services.staged.perspective_event_history_api.logic.get_perspective_event_history`.
    """
    return get_perspective_event_history(db, perspective_id, days)