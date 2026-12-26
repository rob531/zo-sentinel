"""HTTP surface for escalated-to score distribution queries."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import escalated_to_distribution

router = APIRouter(prefix="/api", tags=["axis-score-escalated-to"])


class EscalatedToBucket(BaseModel):
    value: str | None
    count: int
    escalated_true: int
    escalated_false: int


class EscalatedToDistributionResponse(BaseModel):
    source: Literal["mcp_llm_axis_scores"]
    escalated_to: list[EscalatedToBucket]
    total: int
    distinct_values: int


@router.get(
    "/scores/escalated-to",
    response_model=EscalatedToDistributionResponse,
)
def get_escalated_to_distribution(
    db: Session = Depends(get_session),
) -> EscalatedToDistributionResponse:
    distribution = escalated_to_distribution(db)
    return EscalatedToDistributionResponse(**distribution)