"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the staged dispute proposed-axis distribution API.
Intra-service imports are relative so promotion between staged and active
locations does not require rewriting imports.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import proposed_axis_distribution

router = APIRouter(prefix="/api", tags=["disputes"])


class AxisProposalCount(BaseModel):
    axis_name: str
    proposals: int
    open: int
    resolved: int


class ReasonCategoryCount(BaseModel):
    reason_category: str
    count: int


class ProposedAxisDistributionResponse(BaseModel):
    days: int
    total: int
    by_axis: list[AxisProposalCount]
    by_reason_category: list[ReasonCategoryCount]
    generated_at: str


@router.get(
    "/disputes/proposed-axis-distribution",
    response_model=ProposedAxisDistributionResponse,
)
def get_proposed_axis_distribution(
    db: Session = Depends(get_session),
    status: str | None = Query(default=None),
    days: int = Query(default=30, ge=1),
) -> ProposedAxisDistributionResponse:
    return ProposedAxisDistributionResponse.model_validate(
        proposed_axis_distribution(db, status=status, days=days)
    )