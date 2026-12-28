"""router.py -- the service's HTTP surface (one concern, one file).

Thin wrapper that injects the real Session via Depends(get_session) and
delegates to the service's logic module.
"""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_events_seen_mix

router = APIRouter(prefix="/api/perspectives", tags=["perspective_events_seen_mix"])


class ChangeTypeStats(BaseModel):
    change_type: str
    unseen: int
    seen: int


class SeenMixResponse(BaseModel):
    total_events: int
    unseen: int
    seen: int
    unseen_share: float
    by_change_type: List[ChangeTypeStats]
    oldest_unseen_age_hours: Optional[float] = None


@router.get("/events/seen-mix", response_model=SeenMixResponse)
def get_seen_mix(db: Session = Depends(get_session)) -> SeenMixResponse:
    data = perspective_events_seen_mix(db)
    # Convert inner dicts to Pydantic models
    by_change_type_models = [
        ChangeTypeStats(**item) for item in data.get("by_change_type", [])
    ]
    return SeenMixResponse(
        total_events=data.get("total_events", 0),
        unseen=data.get("unseen", 0),
        seen=data.get("seen", 0),
        unseen_share=data.get("unseen_share", 0.0),
        by_change_type=by_change_type_models,
        oldest_unseen_age_hours=data.get("oldest_unseen_age_hours"),
    )