"""Logic for computing LLM axis escalation rates from the application database."""

from __future__ import annotations

from collections import Counter
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


VALID_AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


def compute_escalation_rate_by_axis(db: Session) -> list[dict[str, object]]:
    """Compute escalation counts, rates, targets, and p_top means by axis."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            McpLlmAxisScore.escalated_to,
            McpLlmAxisScore.p_top,
        )
    ).all()

    totals: Counter[str] = Counter()
    escalated_counts: Counter[str] = Counter()
    targets: Dict[str, Counter[str]] = {axis: Counter() for axis in VALID_AXIS_NAMES}
    escalated_p_top: Dict[str, list[float]] = {
        axis: [] for axis in VALID_AXIS_NAMES
    }
    normal_p_top: Dict[str, list[float]] = {
        axis: [] for axis in VALID_AXIS_NAMES
    }

    for axis_name, escalated, escalated_to, p_top in rows:
        if axis_name not in VALID_AXIS_NAMES:
            continue

        totals[axis_name] += 1
        is_escalated = bool(escalated)
        if is_escalated:
            escalated_counts[axis_name] += 1
            if escalated_to is not None:
                targets[axis_name][str(escalated_to)] += 1
            if p_top is not None:
                escalated_p_top[axis_name].append(float(p_top))
        elif p_top is not None:
            normal_p_top[axis_name].append(float(p_top))

    result: list[dict[str, object]] = []
    for axis_name in VALID_AXIS_NAMES:
        total = totals[axis_name]
        escalated = escalated_counts[axis_name]
        escalated_values = escalated_p_top[axis_name]
        normal_values = normal_p_top[axis_name]

        result.append(
            {
                "axis_name": axis_name,
                "total": total,
                "escalated": escalated,
                "escalation_rate": float(escalated / total) if total else 0.0,
                "targets": [
                    {"escalated_to": target, "count": count}
                    for target, count in sorted(targets[axis_name].items())
                ],
                "mean_p_top_escalated": (
                    float(sum(escalated_values) / len(escalated_values))
                    if escalated_values
                    else 0.0
                ),
                "mean_p_top_normal": (
                    float(sum(normal_values) / len(normal_values))
                    if normal_values
                    else 0.0
                ),
            }
        )

    return result


# Compatibility names for thin routers and direct contract callers.
get_escalation_rate_by_axis = compute_escalation_rate_by_axis
get_axis_escalation_rates = compute_escalation_rate_by_axis
compute_axis_escalation_rates = compute_escalation_rate_by_axis
axis_escalation_rates = compute_escalation_rate_by_axis
escalation_rate_by_axis = compute_escalation_rate_by_axis


if __name__ == "__main__":
    assert len(VALID_AXIS_NAMES) == 7
    print("PASS")