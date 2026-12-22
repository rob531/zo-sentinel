"""HTTP surface for unauthenticated-access profiling."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_profile

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class StateCount(BaseModel):
    state: str
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class StaleEntry(BaseModel):
    server_id: str
    source: str
    updated_at: datetime
    age_days: float


class AccessProfileResponse(BaseModel):
    days: int
    by_state: list[StateCount]
    by_source: list[SourceCount]
    stale: list[StaleEntry]


@router.get("/profile", response_model=AccessProfileResponse)
def get_profile(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AccessProfileResponse:
    profile = unauth_access_profile(db, days)
    return AccessProfileResponse(**profile)