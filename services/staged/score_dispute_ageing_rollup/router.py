"""router.py -- HTTP surface for the score_dispute_ageing_rollup service.

Thin wrapper that injects the real DB session via Depends(get_session) and
delegates the heavy lifting to the sibling logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import Dict, List

from app.db import get_session

from .logic import ageing_rollup

router = APIRouter(prefix="/api", tags=["score_dispute_ageing_rollup"])


class AgeingBucket(BaseModel):
    bucket: str
    count: int
    oldest_days: int


class AgeingRollupResponse(BaseModel):
    as_of: str = Field(..., description="ISO‑8601 timestamp of the snapshot")
    total: int = Field(0, description="Total number of disputes")
    by_status: Dict[str, int] = Field(default_factory=dict, description="Counts per status")
    ageing: List[AgeingBucket] = Field(default_factory=list, description="Open disputes bucketed by age")
    by_reason_category: Dict[str, int] = Field(default_factory=dict, description="Counts per reason category")


@router.get("/disputes/ageing-rollup", response_model=AgeingRollupResponse)
def get_ageing_rollup(db: Session = Depends(get_session)) -> AgeingRollupResponse:
    """Return a roll‑up of dispute ageing information."""
    result = ageing_rollup(db)
    return AgeingRollupResponse(**result)