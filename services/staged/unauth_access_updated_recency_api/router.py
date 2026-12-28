"""HTTP surface for unauthenticated-access updated-recency statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_unauth_access_updated_recency

router = APIRouter(
    prefix="/api/registry/unauth-access",
    tags=["unauth-access"],
)


class AccessRecency(BaseModel):
    unauth_access: str
    recent: int
    stale: int
    max_age_hours: float


class SourceRecency(BaseModel):
    source: str
    recent: int
    stale: int


class UpdatedRecencyResponse(BaseModel):
    days: int
    total_rows: int
    by_access: list[AccessRecency]
    by_source: list[SourceRecency]


@router.get("/updated-recency", response_model=UpdatedRecencyResponse)
def get_updated_recency(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> UpdatedRecencyResponse:
    result = get_unauth_access_updated_recency(db, days)
    return UpdatedRecencyResponse(**result)