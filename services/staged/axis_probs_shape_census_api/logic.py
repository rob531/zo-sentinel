"""logic.py -- data/computation layer for axis_probs_shape_census_api.

Provides a single pure function that inspects the `probs` JSON column of
`mcp_llm_axis_scores` and returns a summary of the distinct key‑sets (shapes)
that appear, together with per‑key min/max values and row counts.

The function operates directly on the real SQLAlchemy session obtained from
`app.db.get_session` and the real model `McpLlmAxisScore`. No stub models,
no raw SQL strings, and no outbound calls are used.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore


def axis_probs_shape_census(
    db: Session,
    *,
    axis_name: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """
    Inspect the `probs` JSON column of ``McpLlmAxisScore`` rows.

    Parameters
    ----------
    db:
        Active SQLAlchemy session.
    axis_name:
        If provided, restrict rows to this axis name; otherwise all axes.
    limit:
        Maximum number of distinct shapes to return (after sorting by count).

    Returns
    -------
    dict
        {
            "axis_name": <str | None>,
            "total_rows": int,
            "null_or_non_object_rows": int,
            "shapes": [
                {
                    "keys": [str, ...],          # sorted key list
                    "count": int,
                    "key_min": {k: float, ...},
                    "key_max": {k: float, ...},
                },
                ...
            ],
        }
    """
    # ------------------------------------------------------------------ #
    # Build the base query.
    # ------------------------------------------------------------------ #
    stmt = select(McpLlmAxisScore.axis_name, McpLlmAxisScore.probs)
    if axis_name is not None:
        stmt = stmt.where(McpLlmAxisScore.axis_name == axis_name)

    rows = db.execute(stmt).all()

    total_rows = len(rows)
    null_or_non_object_rows = 0

    # Mapping from a tuple of sorted keys -> aggregation dict.
    agg: Dict[Tuple[str, ...], Dict[str, Any]] = {}

    for row_axis, probs in rows:
        # ``probs`` may be None, a dict, or something else.
        if not isinstance(probs, dict):
            null_or_non_object_rows += 1
            continue

        # Normal dict case.
        keys = sorted(probs.keys())
        key_tuple = tuple(keys)

        if key_tuple not in agg:
            # Initialise aggregation entry.
            agg[key_tuple] = {
                "keys": keys,
                "count": 0,
                "key_min": {k: float("inf") for k in keys},
                "key_max": {k: float("-inf") for k in keys},
            }

        entry = agg[key_tuple]
        entry["count"] += 1

        for k in keys:
            v = probs.get(k)
            if isinstance(v, (int, float)):
                fv = float(v)
                if fv < entry["key_min"][k]:
                    entry["key_min"][k] = fv
                if fv > entry["key_max"][k]:
                    entry["key_max"][k] = fv
            # Non‑numeric values are ignored for min/max; they do not affect
            # the shape determination.

    # Convert aggregation dict to the list format required by the contract.
    shapes: List[Dict[str, Any]] = []
    for entry in agg.values():
        # Replace infinities with None if a key never received a numeric value.
        key_min_clean = {
            k: (None if v == float("inf") else v) for k, v in entry["key_min"].items()
        }
        key_max_clean = {
            k: (None if v == float("-inf") else v) for k, v in entry["key_max"].items()
        }
        shapes.append(
            {
                "keys": entry["keys"],
                "count": entry["count"],
                "key_min": key_min_clean,
                "key_max": key_max_clean,
            }
        )

    # Sort by count descending and apply the limit.
    shapes.sort(key=lambda x: x["count"], reverse=True)
    shapes = shapes[:limit]

    return {
        "axis_name": axis_name,
        "total_rows": total_rows,
        "null_or_non_object_rows": null_or_non_object_rows,
        "shapes": shapes,
    }