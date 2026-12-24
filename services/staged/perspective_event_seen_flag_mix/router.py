"""HTTP surface for perspective event seen-flag distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import perspective_event_seen_flag_mix


router = APIRouter(prefix="/api", tags=["perspective"])


class PerspectiveSeenBreakdown(BaseModel):
    perspective_id: str
    count: int


class SeenBucket(BaseModel):
    seen: bool
    count: int
    perspectives: list[PerspectiveSeenBreakdown]


class SeenMixResponse(BaseModel):
    total: int
    buckets: list[SeenBucket]


@router.get(
    "/perspective/events/seen-mix",
    response_model=SeenMixResponse,
)
def get_perspective_event_seen_mix(
    db: Session = Depends(get_session),
) -> SeenMixResponse:
    result = perspective_event_seen_flag_mix(db)
    return SeenMixResponse(
        total=result["total"],
        buckets=[
            SeenBucket(
                seen=bucket["seen"],
                count=bucket["count"],
                perspectives=[
                    PerspectiveSeenBreakdown(
                        perspective_id=item["perspective_id"],
                        count=item["count"],
                    )
                    for item in bucket["perspectives"]
                ],
            )
            for bucket in result["buckets"]
        ],
    )