"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import get_verdict_transition_matrix as _get_verdict_transition_matrix
except ImportError:
    try:
        from .logic import compute_verdict_transition_matrix as _get_verdict_transition_matrix
    except ImportError:
        from .logic import verdict_transition_matrix as _get_verdict_transition_matrix


router = APIRouter(prefix="/api", tags=["registry-verdict-transitions"])


class VerdictTransitionBucket(BaseModel):
    from_verdict: str
    to_verdict: str
    count: int


class VerdictTransitionResponse(BaseModel):
    days: int
    buckets: list[VerdictTransitionBucket]
    totals: dict[str, int]


@router.get(
    "/registry/verdict-transitions",
    response_model=VerdictTransitionResponse,
)
def get_verdict_transitions(
    days: int = Query(default=30, ge=1),
    source: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> VerdictTransitionResponse:
    result = _get_verdict_transition_matrix(db, days=days, source=source)
    return VerdictTransitionResponse(
        days=result["days"],
        buckets=result["buckets"],
        totals=result["totals"],
    )