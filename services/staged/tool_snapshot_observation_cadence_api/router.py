"""HTTP surface for tool snapshot observation cadence."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import observation_cadence

router = APIRouter(prefix="/api", tags=["tool_snapshot_observation_cadence_api"])


class ObservationCadencePoint(BaseModel):
    read_date: date
    servers: int
    tools: int
    observations: int


class ObservationCadenceResponse(BaseModel):
    days: int
    server_count: int
    tool_count: int
    read_date_count: int
    median_observations_per_server_day: float | None
    series: list[ObservationCadencePoint]


@router.get("/tools/observation-cadence", response_model=ObservationCadenceResponse)
def get_observation_cadence(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> ObservationCadenceResponse:
    result = observation_cadence(db, days)
    payload = dict(result)
    payload["days"] = days
    return ObservationCadenceResponse(**payload)