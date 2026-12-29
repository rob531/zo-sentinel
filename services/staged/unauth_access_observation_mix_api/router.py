"""router.py -- the service's HTTP surface for recorded unauthenticated-access observations."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import observation_mix

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class UnauthAccessBucket(BaseModel):
    unauth_access: str
    rows: int
    servers: int
    share: float


class SourceBucket(BaseModel):
    source: str
    rows: int
    servers: int


class ObservationMixResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    by_unauth_access: list[UnauthAccessBucket]
    by_source: list[SourceBucket]
    last_updated: str | None


@router.get("/observation-mix", response_model=ObservationMixResponse)
def get_observation_mix(
    db: Session = Depends(get_session),
    top_n: int = Query(default=25, ge=1),
) -> ObservationMixResponse:
    return observation_mix(db, top_n)