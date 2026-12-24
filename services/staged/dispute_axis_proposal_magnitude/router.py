"""HTTP surface for dispute-axis proposal magnitude."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import dispute_axis_proposal_magnitude

router = APIRouter(prefix="/api/scoring", tags=["scoring"])


class AxesPerDisputeItem(BaseModel):
    bucket: str
    count: int


class ProposedTierMixItem(BaseModel):
    proposed_overall_risk: str | None
    count: int


class HotAxisItem(BaseModel):
    axis: str
    count: int


class DisputeAxisProposalMagnitudeResponse(BaseModel):
    status: str | None
    total: int
    axes_per_dispute: list[AxesPerDisputeItem]
    proposed_tier_mix: list[ProposedTierMixItem]
    hot_axes: list[HotAxisItem]


@router.get(
    "/dispute-axis-magnitude",
    response_model=DisputeAxisProposalMagnitudeResponse,
)
def get_dispute_axis_proposal_magnitude(
    status: str | None = None,
    db: Session = Depends(get_session),
) -> DisputeAxisProposalMagnitudeResponse:
    result = dispute_axis_proposal_magnitude(db, status)
    result.setdefault("status", status)
    return DisputeAxisProposalMagnitudeResponse(**result)