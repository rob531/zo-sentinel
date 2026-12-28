"""router.py -- the service's HTTP surface.

Exposes `router` for the registry-events type-mix endpoint. The router injects
the application's SQLAlchemy session and delegates the aggregation to the
service logic.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_type_mix

router = APIRouter(prefix="/api", tags=["registry-events"])


class TypeMixBucket(BaseModel):
    registry_type: str
    ecosystem: str
    event_count: int
    server_count: int
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class TypeMixResponse(BaseModel):
    total_events: int
    buckets: list[TypeMixBucket]
    generated_at: str


@router.get("/registry-events/type-mix", response_model=TypeMixResponse)
def get_registry_events_type_mix(
    db: Session = Depends(get_session),
) -> TypeMixResponse:
    result = get_type_mix(db)
    buckets = result.get("buckets", [])
    generated_at = result.get("generated_at")

    if not generated_at:
        generated_at = datetime.now(timezone.utc).isoformat()

    return TypeMixResponse(
        total_events=result.get("total_events", 0),
        buckets=buckets,
        generated_at=generated_at,
    )