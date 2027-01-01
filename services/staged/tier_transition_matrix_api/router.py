from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent

from .logic import get_transition_matrix

router = APIRouter(prefix="/api", tags=["perspectives"])


class TierTransition(BaseModel):
    old_tier: str | None
    new_tier: str | None
    count: int
    servers: int


class TierTransitionMatrixResponse(BaseModel):
    total_events: int
    transitions: list[TierTransition]
    by_change_type: dict[str, int]


@router.get(
    "/perspectives/tier-transitions",
    response_model=TierTransitionMatrixResponse,
)
def get_tier_transitions(
    db: Session = Depends(get_session),
) -> TierTransitionMatrixResponse:
    matrix = get_transition_matrix(db)
    return TierTransitionMatrixResponse(
        total_events=matrix["total_events"],
        transitions=[
            TierTransition(
                old_tier=transition["old_tier"],
                new_tier=transition["new_tier"],
                count=transition["count"],
                servers=transition["servers"],
            )
            for transition in matrix["transitions"]
        ],
        by_change_type=matrix["by_change_type"],
    )