"""HTTP surface for dispute tier agreement comparisons."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_tier_agreement

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class DisputeTierAgreement(BaseModel):
    id: int
    server_id: str
    proposed_overall_risk: str
    current_risk_tier: str | None
    agrees: bool
    status: str
    created_at: datetime


class TierAgreementResponse(BaseModel):
    disputes: list[DisputeTierAgreement]
    agree_count: int
    disagree_count: int
    by_status: dict[str, int]


@router.get("/tier-agreement", response_model=TierAgreementResponse)
def get_dispute_tier_agreement(
    status: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> TierAgreementResponse:
    payload = get_tier_agreement(db, status=status)
    return TierAgreementResponse.model_validate(payload)