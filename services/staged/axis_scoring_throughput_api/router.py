"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, date
from typing import List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# logic function that performs the DB aggregation
from .logic import get_throughput_stats

router = APIRouter(prefix="/api/scoring", tags=["scoring"])


class DayStat(BaseModel):
    date: date
    rows: int
    servers: List[int] = Field(default_factory=list)


class AxisStat(BaseModel):
    axis_name: str
    rows: int
    mean_p_top: float
    escalated_count: int


class ModelStat(BaseModel):
    model_version: str
    rows: int


class RuleVersionStat(BaseModel):
    decision_rule_version: str
    rows: int


class ThroughputResponse(BaseModel):
    days: int
    total_rows: int
    by_day: List[DayStat]
    by_axis: List[AxisStat]
    by_model: List[ModelStat]
    by_rule_version: List[RuleVersionStat]
    generated_at: datetime


@router.get(
    "/throughput",
    response_model=ThroughputResponse,
    summary="Scoring throughput statistics",
)
def get_throughput(
    days: int = Query(7, ge=1, description="Number of days to look back"),
    db: Session = Depends(get_session),
) -> ThroughputResponse:
    """
    Return throughput statistics for LLM axis scoring.

    The heavy lifting is performed in `services.staged.axis_scoring_throughput_api.logic`.
    """
    stats = get_throughput_stats(db, days)

    return ThroughputResponse(
        days=days,
        total_rows=stats["total_rows"],
        by_day=[DayStat(**d) for d in stats["by_day"]],
        by_axis=[AxisStat(**a) for a in stats["by_axis"]],
        by_model=[ModelStat(**m) for m in stats["by_model"]],
        by_rule_version=[RuleVersionStat(**r) for r in stats["by_rule_version"]],
        generated_at=stats["generated_at"],
    )