"""HTTP surface for axis score label/index consistency checks."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import label_index_consistency

router = APIRouter(prefix="/api", tags=["scores"])


class LabelIndexPair(BaseModel):
    label: str
    label_index: int
    count: int


class AxisConsistency(BaseModel):
    axis_name: str
    pairs: list[LabelIndexPair]
    inconsistent: bool


class LabelIndexConsistencyResponse(BaseModel):
    axis: str | None
    axes: list[AxisConsistency]


@router.get(
    "/scores/label-index-consistency",
    response_model=LabelIndexConsistencyResponse,
)
def get_label_index_consistency(
    axis: str | None = None,
    db: Session = Depends(get_session),
) -> LabelIndexConsistencyResponse:
    result = label_index_consistency(db, axis)
    if isinstance(result, dict):
        return LabelIndexConsistencyResponse(
            axis=result.get("axis", axis),
            axes=result.get("axes", []),
        )
    return LabelIndexConsistencyResponse(axis=axis, axes=result)