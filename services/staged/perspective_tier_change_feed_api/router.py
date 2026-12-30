from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tier_change_feed

router = APIRouter(prefix="/api", tags=["perspectives"])


class TierChange(BaseModel):
    server_id: str
    change_type: str
    old_tier: str | None = None
    new_tier: str | None = None
    seen: bool
    created_at: datetime


class TierChangeFeed(BaseModel):
    perspective_id: str
    changes: list[TierChange]
    total: int


@router.get(
    "/perspectives/{perspective_id}/tier-changes",
    response_model=TierChangeFeed,
)
def get_tier_change_feed(
    perspective_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_session),
) -> TierChangeFeed:
    feed = tier_change_feed(db, perspective_id=perspective_id, limit=limit)
    return TierChangeFeed(
        perspective_id=perspective_id,
        changes=feed["changes"],
        total=feed["total"],
    )