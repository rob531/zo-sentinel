"""HTTP surface for the axis scored-server count API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_axis_scored_server_counts

router = APIRouter(
    prefix="/api/axis",
    tags=["axis"],
)


class AxisCount(BaseModel):
    axis_name: str
    scored_servers: int
    score_rows: int


class AxisScoredServerCountResponse(BaseModel):
    axes: list[AxisCount]


@router.get(
    "/scored-server-count",
    response_model=AxisScoredServerCountResponse,
)
def get_scored_server_count(
    db: Session = Depends(get_session),
) -> AxisScoredServerCountResponse:
    axes = get_axis_scored_server_counts(db)
    return AxisScoredServerCountResponse(axes=axes)