"""HTTP surface for cadence job runtime trends."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import runtime_trend

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class JobRuntimeTrend(BaseModel):
    job: str
    runs: int
    ok: int
    failed: int
    median_seconds: float | None
    max_seconds: float | None
    rows_affected_total: int
    last_status: str | None


class GlobalRuntimeTrend(BaseModel):
    median_seconds: float | None
    max_seconds: float | None


class RuntimeTrendResponse(BaseModel):
    days: int
    jobs: list[JobRuntimeTrend]
    global_: GlobalRuntimeTrend = Field(alias="global")


@router.get("/runtime-trend", response_model=RuntimeTrendResponse)
def get_runtime_trend(
    job: str | None = Query(default=None),
    days: int = Query(default=14, ge=1, le=90),
    db: Session = Depends(get_session),
) -> RuntimeTrendResponse:
    return RuntimeTrendResponse(**runtime_trend(db, job=job, days=days))