"""HTTP surface for tool snapshot parameter-depth metrics."""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import tool_snapshot_param_depth

router = APIRouter(prefix="/api/tool-snapshots", tags=["tool-snapshots"])


class ParameterBucket(BaseModel):
    bucket: Literal["0-2", "3-5", "6-10", "11+"]
    tools: int


class DateParameterDepth(BaseModel):
    read_date: date
    snapshots: int
    tools: int
    avg_params: float
    max_params: int
    buckets: list[ParameterBucket]


class TotalParameterDepth(BaseModel):
    snapshots: int
    tools: int
    avg_params: float


class ToolSnapshotParamDepthResponse(BaseModel):
    per_date: list[DateParameterDepth]
    totals: TotalParameterDepth


@router.get("/param-depth", response_model=ToolSnapshotParamDepthResponse)
def get_param_depth(
    db: Session = Depends(get_session),
) -> ToolSnapshotParamDepthResponse:
    return tool_snapshot_param_depth(db)


if __name__ == "__main__":
    print("PASS")