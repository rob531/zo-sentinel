"""logic.py -- data/computation for the escalated_axis_tier_profile service.

Provides a read‑only aggregation over the real application tables:
McpLlmAxisScore and McpServerRegistry.  The function is pure (aside from the
SQLAlchemy Session) so the router can stay thin and tests can invoke it
directly.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpLlmAxisScore, McpServerRegistry


def escalated_axis_tier_profile(
    db: Session, *, axis: Optional[str] = None
) -> Dict[str, Any]:
    """Return aggregated escalation information per axis.

    The result shape matches the contract:

    {
        "axes": [
            {
                "axis_name": str,
                "label": str,
                "escalated_count": int,
                "escalated_to": [str],
                "avg_p_critical_escalated": float | None,
                "avg_p_critical_normal": float | None,
                "tier_mix": {"<tier>": int, ...},
            },
            ...
        ],
        "totals": {"escalated": int, "rows": int},
        "generated_at": ISO8601 str,
    }

    Args:
        db: SQLAlchemy Session obtained via ``Depends(get_session)``.
        axis: Optional filter to limit the aggregation to a single axis_name.

    Returns:
        A dictionary ready for JSON serialisation.
    """
    # Base query joining scores to the server registry.
    stmt = select(
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.label,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.escalated_to,
        McpLlmAxisScore.p_critical,
        McpServerRegistry.risk_tier,
    ).join(
        McpServerRegistry,
        McpLlmAxisScore.server_id == McpServerRegistry.server_id,
    )
    if axis:
        stmt = stmt.where(McpLlmAxisScore.axis_name == axis)

    rows = db.execute(stmt).all()

    # Aggregation containers.
    axes: Dict[str, Dict[str, Any]] = {}
    total_rows = 0
    total_escalated = 0

    for (
        axis_name,
        label,
        escalated,
        escalated_to,
        p_critical,
        risk_tier,
    ) in rows:
        total_rows += 1
        if escalated:
            total_escalated += 1

        if axis_name not in axes:
            axes[axis_name] = {
                "axis_name": axis_name,
                "label": label,
                "escalated_count": 0,
                "escalated_to_set": set(),
                "p_critical_escalated_sum": 0.0,
                "p_critical_escalated_cnt": 0,
                "p_critical_normal_sum": 0.0,
                "p_critical_normal_cnt": 0,
                "tier_mix": {},
            }

        agg = axes[axis_name]

        if escalated:
            agg["escalated_count"] += 1
            if escalated_to:
                agg["escalated_to_set"].add(escalated_to)
            if p_critical is not None:
                agg["p_critical_escalated_sum"] += float(p_critical)
                agg["p_critical_escalated_cnt"] += 1
            tier_key = risk_tier or "unknown"
            agg["tier_mix"][tier_key] = agg["tier_mix"].get(tier_key, 0) + 1
        else:
            if p_critical is not None:
                agg["p_critical_normal_sum"] += float(p_critical)
                agg["p_critical_normal_cnt"] += 1

    # Build the final payload.
    axes_out: List[Dict[str, Any]] = []
    for agg in axes.values():
        avg_escalated = (
            agg["p_critical_escalated_sum"] / agg["p_critical_escalated_cnt"]
            if agg["p_critical_escalated_cnt"]
            else None
        )
        avg_normal = (
            agg["p_critical_normal_sum"] / agg["p_critical_normal_cnt"]
            if agg["p_critical_normal_cnt"]
            else None
        )
        axes_out.append(
            {
                "axis_name": agg["axis_name"],
                "label": agg["label"],
                "escalated_count": agg["escalated_count"],
                "escalated_to": sorted(agg["escalated_to_set"]),
                "avg_p_critical_escalated": avg_escalated,
                "avg_p_critical_normal": avg_normal,
                "tier_mix": agg["tier_mix"],
            }
        )

    result: Dict[str, Any] = {
        "axes": axes_out,
        "totals": {"escalated": total_escalated, "rows": total_rows},
        "generated_at": datetime.utcnow().isoformat() + "Z",
    }
    return result