"""HTTP surface for axis p-top spread summaries."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_score_p_top_spread_by_axis

router = APIRouter(prefix="/api", tags=["axis-score"])


class AxisPTopSpread(BaseModel):
    axis_name: str
    n: int
    min: float
    p25: float
    median: float
    p75: float
    max: float
    mean: float
    stdev: float
    spread: float


class AxisPTopSpreadResponse(BaseModel):
    generated_at: datetime
    axes: list[AxisPTopSpread]


@router.get("/axis/p-top-spread", response_model=AxisPTopSpreadResponse)
def get_axis_p_top_spread(
    db: Session = Depends(get_session),
    axis_name: str | None = None,
) -> AxisPTopSpreadResponse:
    result: Any = axis_score_p_top_spread_by_axis(db, axis_name=axis_name)

    if isinstance(result, dict):
        payload = dict(result)
    else:
        payload = {"axes": result}

    payload.setdefault("generated_at", datetime.now(timezone.utc))
    payload["axes"] = [AxisPTopSpread(**axis) for axis in payload.get("axes", [])]
    return AxisPTopSpreadResponse(**payload)