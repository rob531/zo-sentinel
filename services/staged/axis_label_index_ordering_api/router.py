"""HTTP surface for axis label index ordering."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

try:
    from .logic import axis_label_index_ordering as _axis_label_index_ordering
except ImportError:
    from .logic import get_axis_label_index_ordering as _axis_label_index_ordering


router = APIRouter(prefix="/api/axis", tags=["axis"])

_VALID_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)
_VALID_AXIS_NAMES = set(_VALID_AXES)


class LabelIndexEntry(BaseModel):
    label: str
    label_index: int
    count: int


class AxisOrdering(BaseModel):
    axis_name: str
    labels: list[LabelIndexEntry]


class AxisLabelIndexOrderingResponse(BaseModel):
    axes: list[AxisOrdering]


def _as_axes(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, Mapping):
        if "axes" in raw:
            raw = raw["axes"]
        else:
            raw = [
                {"axis_name": axis_name, "labels": labels}
                for axis_name, labels in raw.items()
            ]

    axes: list[dict[str, Any]] = []
    for item in raw or []:
        if isinstance(item, Mapping):
            axes.append(dict(item))
        elif isinstance(item, tuple) and len(item) == 2:
            axes.append({"axis_name": item[0], "labels": item[1]})
    return axes


@router.get(
    "/label-index-ordering",
    response_model=AxisLabelIndexOrderingResponse,
)
def get_label_index_ordering(
    axis_name: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> AxisLabelIndexOrderingResponse:
    if axis_name is not None and axis_name not in _VALID_AXIS_NAMES:
        raise HTTPException(status_code=404, detail=f"Unknown axis: {axis_name}")

    raw = _axis_label_index_ordering(db, axis_name=axis_name)
    raw_axes = _as_axes(raw)

    by_name = {
        axis["axis_name"]: axis.get("labels", [])
        for axis in raw_axes
        if axis.get("axis_name") in _VALID_AXIS_NAMES
    }
    if axis_name is not None:
        by_name = {axis_name: by_name.get(axis_name, [])}

    axes: list[AxisOrdering] = []
    for valid_axis_name in _VALID_AXES:
        if valid_axis_name not in by_name:
            continue

        labels = [
            LabelIndexEntry(
                label=str(label["label"]),
                label_index=int(label["label_index"]),
                count=int(label["count"]),
            )
            for label in by_name[valid_axis_name]
        ]
        labels.sort(key=lambda label: label.label_index)
        axes.append(AxisOrdering(axis_name=valid_axis_name, labels=labels))

    return AxisLabelIndexOrderingResponse(axes=axes)