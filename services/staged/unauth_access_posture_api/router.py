"""HTTP surface for the unauthenticated-access posture API."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_unauth_access_posture

router = APIRouter(prefix="/api/unauth", tags=["unauth"])


class SourcePosture(BaseModel):
    source: str
    count: int
    distinct_servers: int


class UnauthAccessPostureResponse(BaseModel):
    total_servers: int
    by_state: dict[str, int]
    by_source: list[SourcePosture]
    by_tier: dict[str, int]
    stale_rows: int
    generated_at: datetime


@router.get("/posture", response_model=UnauthAccessPostureResponse)
def get_posture(
    source: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> UnauthAccessPostureResponse:
    posture = get_unauth_access_posture(db, source=source)
    return UnauthAccessPostureResponse.model_validate(posture)