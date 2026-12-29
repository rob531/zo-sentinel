"""logic.py -- escalation-mix computation over the real LLM axis scores."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_escalation_mix(
    db: Session,
    axis_name: Optional[str] = None,
    days: Optional[int] = None,
) -> Dict[str, object]:
    """Return escalation counts and target-tier mix per axis."""
    statement = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
    )

    if axis_name is not None:
        statement = statement.where(McpLlmAxisScore.axis_name == axis_name)

    if days is not None:
        cutoff = datetime.utcnow() - timedelta(days=days)
        statement = statement.where(McpLlmAxisScore.scored_at >= cutoff)

    rows = db.execute(statement).all()

    by_axis_values: Dict[str, Dict[str, object]] = {}
    overall_escalated = 0
    overall_total = 0

    for row_axis_name, escalated, escalated_to in rows:
        axis_key = row_axis_name or "unknown"
        axis = by_axis_values.setdefault(
            axis_key,
            {
                "axis_name": axis_key,
                "escalated_count": 0,
                "total": 0,
                "escalated_to_mix": {},
            },
        )

        axis["total"] = int(axis["total"]) + 1
        overall_total += 1

        if escalated:
            axis["escalated_count"] = int(axis["escalated_count"]) + 1
            overall_escalated += 1
            tier = escalated_to or "unknown"
            mix = axis["escalated_to_mix"]
            mix[tier] = int(mix.get(tier, 0)) + 1

    by_axis: List[Dict[str, object]] = []
    for axis in by_axis_values.values():
        mix = axis["escalated_to_mix"]
        axis["escalated_to_mix"] = {
            tier: mix[tier] for tier in sorted(mix)
        }
        by_axis.append(axis)

    by_axis.sort(key=lambda item: item["axis_name"])

    return {
        "by_axis": by_axis,
        "overall": {
            "escalated_count": overall_escalated,
            "total": overall_total,
        },
    }


def escalation_mix(
    db: Session,
    axis_name: Optional[str] = None,
    days: Optional[int] = None,
) -> Dict[str, object]:
    """Compatibility alias for :func:`get_escalation_mix`."""
    return get_escalation_mix(db, axis_name=axis_name, days=days)