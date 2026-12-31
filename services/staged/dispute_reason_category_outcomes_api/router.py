"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import reason_category_outcomes

router = APIRouter(
    prefix="/api/disputes/reason-category-outcomes",
    tags=["disputes"],
)


class StatusCount(BaseModel):
    status: str | None
    count: int


class ReasonCategoryOutcome(BaseModel):
    reason_category: str | None
    total: int
    by_status: list[StatusCount]
    median_resolution_hours: float | None


class ReasonCategoryOutcomesResponse(BaseModel):
    total: int
    by_reason_category: list[ReasonCategoryOutcome]
    unresolved: int


@router.get("", response_model=ReasonCategoryOutcomesResponse)
def get_reason_category_outcomes(
    db: Session = Depends(get_session),
    status: str | None = None,
) -> ReasonCategoryOutcomesResponse:
    return ReasonCategoryOutcomesResponse(
        **reason_category_outcomes(db, status=status)
    )