"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for mounting and delegates data analysis to logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import axis_probs_shape_distribution

router = APIRouter(prefix="/api/axis", tags=["axis"])


class AxisProbShape(BaseModel):
    axis_name: str
    rows: int
    distinct_shapes: int
    label_count_min: int | None
    label_count_max: int | None
    label_count_mode: int | None
    empty_probs_rows: int


class ProbsShapeResponse(BaseModel):
    axes: list[AxisProbShape]


@router.get("/probs-shape", response_model=ProbsShapeResponse)
def get_probs_shape(db: Session = Depends(get_session)) -> ProbsShapeResponse:
    payload = axis_probs_shape_distribution(db)
    return ProbsShapeResponse(**payload)