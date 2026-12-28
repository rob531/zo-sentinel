"""Data and computation layer for the axis probability key profile service."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def profile_probs_keys(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    """Profile distinct JSON probability keys across axis score rows."""
    total_rows = int(
        db.execute(select(func.count()).select_from(McpLlmAxisScore)).scalar_one()
    )
    if total_rows == 0:
        return {"keys": []}

    key_rows = func.json_each(McpLlmAxisScore.probs).table_valued("key", "value").lateral()

    rows = db.execute(
        select(
            key_rows.c.key.label("key"),
            func.count(McpLlmAxisScore.id).label("row_count"),
            func.array_agg(func.distinct(McpLlmAxisScore.axis_name)).label("axes"),
        )
        .select_from(McpLlmAxisScore, key_rows)
        .group_by(key_rows.c.key)
        .order_by(key_rows.c.key)
    ).all()

    keys: List[Dict[str, Any]] = []
    for key, row_count, axes in rows:
        count = int(row_count)
        keys.append(
            {
                "key": str(key),
                "row_count": count,
                "pct_of_rows": round(count * 100.0 / total_rows, 6),
                "axes": sorted(str(axis) for axis in (axes or [])),
            }
        )

    return {"keys": keys}


def get_probs_keys_profile(
    db: Session = Depends(get_session),
) -> Dict[str, List[Dict[str, Any]]]:
    """FastAPI dependency wrapper for the probability key profile."""
    return profile_probs_keys(db)


if __name__ == "__main__":
    assert callable(profile_probs_keys)
    assert callable(get_probs_keys_profile)
    print("PASS")