"""HTTP surface for validating label-index consistency across LLM axis scores."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_label_index_report

router = APIRouter(prefix="/api/axis-scores", tags=["mcp-llm-axis-scores"])


class AxisLabelIndex(BaseModel):
    axis_name: str
    label: str
    label_index: int
    distinct_label_indexes: list[int]
    distinct_labels: list[str]
    consistent: bool
    row_count: int


class LabelIndexResponse(BaseModel):
    axes: list[AxisLabelIndex]
    inconsistent_axes: list[str]
    generated_at: datetime


@router.get("/label-index", response_model=LabelIndexResponse)
def get_label_index(
    axis: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> LabelIndexResponse:
    return get_label_index_report(db, axis=axis)