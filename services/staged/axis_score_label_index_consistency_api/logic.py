"""logic.py -- label/index consistency computation for scored axes.

Reads the authoritative application score table through the real SQLAlchemy
session and groups observed label/index pairs per axis.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore


def label_index_consistency(
    db: Session, axis: Optional[str] = None
) -> Dict[str, Any]:
    """Return label/index pairs and consistency flags for one or all axes."""
    query = (
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            func.count(McpLlmAxisScore.id),
        )
        .group_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
        )
        .order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
        )
    )
    if axis is not None:
        query = query.where(McpLlmAxisScore.axis_name == axis)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for axis_name, label, label_index, count in db.execute(query).all():
        if axis_name is None or label is None or label_index is None:
            continue
        grouped.setdefault(str(axis_name), []).append(
            {
                "label": str(label),
                "label_index": int(label_index),
                "count": int(count),
            }
        )

    axes: List[Dict[str, Any]] = []
    for axis_name, pairs in grouped.items():
        labels_to_indexes: Dict[str, set[int]] = {}
        indexes_to_labels: Dict[int, set[str]] = {}
        for pair in pairs:
            label = pair["label"]
            label_index = pair["label_index"]
            labels_to_indexes.setdefault(label, set()).add(label_index)
            indexes_to_labels.setdefault(label_index, set()).add(label)

        inconsistent = any(
            len(indexes) > 1 for indexes in labels_to_indexes.values()
        ) or any(len(labels) > 1 for labels in indexes_to_labels.values())

        axes.append(
            {
                "axis_name": axis_name,
                "pairs": pairs,
                "inconsistent": inconsistent,
            }
        )

    return {"axis": axis, "axes": axes}


def get_label_index_consistency(
    db: Session, axis: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility wrapper for the label/index consistency computation."""
    return label_index_consistency(db, axis)


def axis_label_index_consistency(
    db: Session, axis: Optional[str] = None
) -> Dict[str, Any]:
    """Compatibility wrapper for the label/index consistency computation."""
    return label_index_consistency(db, axis)