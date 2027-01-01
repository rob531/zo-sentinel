"""HTTP surface for the axis probability shape census service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_probs_shape_census

router = APIRouter(prefix="/api/axis", tags=["axis"])


class ProbsShapeEntry(BaseModel):
    keys: list[str]
    count: int
    key_min: dict[str, float]
    key_max: dict[str, float]


class AxisProbsShapeCensusResponse(BaseModel):
    axis_name: str | None
    total_rows: int
    null_or_non_object_rows: int
    shapes: list[ProbsShapeEntry]


@router.get(
    "/probs-shape",
    response_model=AxisProbsShapeCensusResponse,
)
def get_axis_probs_shape(
    axis_name: str | None = None,
    limit: int = 100,
    db: Session = Depends(get_session),
) -> AxisProbsShapeCensusResponse:
    payload = axis_probs_shape_census(db, axis_name=axis_name, limit=limit)
    return AxisProbsShapeCensusResponse.model_validate(payload)