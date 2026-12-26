"""router.py -- the service's HTTP surface for label semantic drift.

Exposes `router`, injects the application database session, and delegates
aggregation to the service's relative logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import label_drift

router = APIRouter(prefix="/api/axis-scores", tags=["axis-scores"])


class LabelIndexValue(BaseModel):
    label: str
    label_index_values: list[int]
    count: int


class AxisLabels(BaseModel):
    axis_name: str
    labels: list[LabelIndexValue]


class DriftLabel(BaseModel):
    axis_name: str
    label: str
    label_index_values: list[int]


class LabelDriftResponse(BaseModel):
    axes: list[AxisLabels]
    drift: list[DriftLabel]
    total_rows: int


@router.get("/label-drift", response_model=LabelDriftResponse)
def get_label_drift(db: Session = Depends(get_session)) -> LabelDriftResponse:
    return label_drift(db)