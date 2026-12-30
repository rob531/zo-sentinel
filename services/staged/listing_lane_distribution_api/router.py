from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import lane_distribution

router = APIRouter(prefix="/api", tags=["listing"])


class LaneCount(BaseModel):
    lane: str
    observations: int
    distinct_servers: int


class LaneDistributionResponse(BaseModel):
    days: int
    lanes: list[LaneCount]
    generated_at: str


def _lane_entry(row: Any) -> LaneCount:
    if isinstance(row, dict):
        lane = row.get("lane", "unknown")
        observations = row.get("observations", 0)
        distinct_servers = row.get("distinct_servers", 0)
    elif hasattr(row, "lane"):
        lane = row.lane
        observations = row.observations
        distinct_servers = row.distinct_servers
    else:
        lane, observations, distinct_servers = row

    return LaneCount(
        lane=str(lane) if lane is not None else "unknown",
        observations=int(observations),
        distinct_servers=int(distinct_servers),
    )


@router.get(
    "/listing/lane-distribution",
    response_model=LaneDistributionResponse,
)
def get_lane_distribution(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> LaneDistributionResponse:
    rows = lane_distribution(db, days)
    return LaneDistributionResponse(
        days=days,
        lanes=[_lane_entry(row) for row in rows],
        generated_at=datetime.now(timezone.utc).isoformat(),
    )