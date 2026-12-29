"""logic.py -- the service's data/computation layer for critical-danger gaps.

Queries the real application score model through the application's SQLAlchemy
session. No alternate data source or write operation is used.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def compute_axis_critical_danger_gap(
    db: Session, days: int = 30
) -> List[Dict[str, object]]:
    """Return per-axis critical/danger probability gap statistics.

    Only scores within the requested UTC time window are included. Axes are
    ordered by descending mean critical-minus-danger probability gap.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    dominant = case(
        (McpLlmAxisScore.p_critical > McpLlmAxisScore.p_danger, 1),
        else_=0,
    )

    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name.label("axis"),
            func.count().label("n"),
            func.avg(
                McpLlmAxisScore.p_critical - McpLlmAxisScore.p_danger
            ).label("mean_gap"),
            func.sum(dominant).label("critical_dominant_count"),
            func.avg(McpLlmAxisScore.p_critical).label("mean_p_critical"),
            func.avg(McpLlmAxisScore.p_danger).label("mean_p_danger"),
        )
        .where(McpLlmAxisScore.scored_at >= cutoff)
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(
            func.avg(
                McpLlmAxisScore.p_critical - McpLlmAxisScore.p_danger
            ).desc()
        )
    ).all()

    return [
        {
            "axis": str(axis),
            "n": int(n),
            "mean_gap": float(mean_gap),
            "critical_dominant_count": int(critical_dominant_count or 0),
            "mean_p_critical": float(mean_p_critical),
            "mean_p_danger": float(mean_p_danger),
        }
        for axis, n, mean_gap, critical_dominant_count, mean_p_critical, mean_p_danger in rows
    ]


# Keep a concise service-oriented name available to routers and direct callers.
axis_critical_danger_gap = compute_axis_critical_danger_gap