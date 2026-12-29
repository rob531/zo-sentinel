"""HTTP surface for the proposed tier-shift mix API."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import proposed_tier_shift_mix

router = APIRouter(prefix="/api", tags=["disputes"])


class ProposedTierShift(BaseModel):
    server_id: str
    current_tier: str | None
    proposed_tier: str
    direction: Literal["upgrade", "downgrade", "same", "unknown"]
    disputes: int


class ProposedTierShiftMixResponse(BaseModel):
    total: int
    shifts: list[ProposedTierShift]


@router.get(
    "/disputes/proposed-tier-shift-mix",
    response_model=ProposedTierShiftMixResponse,
)
def get_proposed_tier_shift_mix(
    db: Session = Depends(get_session),
) -> ProposedTierShiftMixResponse:
    result = proposed_tier_shift_mix(db)
    return ProposedTierShiftMixResponse(
        total=result["total"],
        shifts=result["shifts"],
    )