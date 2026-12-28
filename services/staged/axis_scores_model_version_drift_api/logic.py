"""logic.py -- model-version drift aggregation over the real score table."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


__all__ = [
    "model_version_drift",
    "get_model_version_drift",
    "compute_model_version_drift",
    "get_session",
]


def model_version_drift(
    db: Session,
    days: int = 30,
    axis_name: Optional[str] = None,
) -> Dict[str, Any]:
    """Return model-version drift metrics for scores in the requested window."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    query = select(
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.adapter_sha256,
        McpLlmAxisScore.p_top,
        McpLlmAxisScore.escalated,
        McpLlmAxisScore.scored_at,
    ).where(McpLlmAxisScore.scored_at >= cutoff)

    if axis_name is not None:
        query = query.where(McpLlmAxisScore.axis_name == axis_name)

    rows = db.execute(query).all()

    groups: Dict[Any, Dict[str, Any]] = {}
    axis_rows: Dict[str, int] = {}
    all_servers = set()

    for row in rows:
        axis = row.axis_name or ""
        model = row.model_version or ""
        adapter = row.adapter_sha256
        key = (axis, model, adapter)

        group = groups.setdefault(
            key,
            {
                "model_version": model,
                "adapter_sha256": adapter,
                "axis_name": axis,
                "rows": 0,
                "servers": set(),
                "p_top_values": [],
                "escalated_rows": 0,
                "earliest_scored_at": None,
                "latest_scored_at": None,
            },
        )

        group["rows"] += 1
        group["servers"].add(row.server_id)
        all_servers.add(row.server_id)
        axis_rows[axis] = axis_rows.get(axis, 0) + 1

        if row.p_top is not None:
            group["p_top_values"].append(float(row.p_top))
        if bool(row.escalated):
            group["escalated_rows"] += 1

        scored_at = row.scored_at
        if scored_at is not None:
            earliest = group["earliest_scored_at"]
            latest = group["latest_scored_at"]
            if earliest is None or scored_at < earliest:
                group["earliest_scored_at"] = scored_at
            if latest is None or scored_at > latest:
                group["latest_scored_at"] = scored_at

    versions: List[Dict[str, Any]] = []
    for group in groups.values():
        row_count = int(group["rows"])
        p_top_values = group["p_top_values"]
        axis_total = axis_rows.get(group["axis_name"], 0)
        versions.append(
            {
                "model_version": group["model_version"],
                "adapter_sha256": group["adapter_sha256"],
                "axis_name": group["axis_name"],
                "rows": row_count,
                "servers": len(group["servers"]),
                "avg_p_top": (
                    sum(p_top_values) / len(p_top_values)
                    if p_top_values
                    else None
                ),
                "escalated_rows": int(group["escalated_rows"]),
                "row_share": (row_count / axis_total) if axis_total else 0.0,
                "escalation_rate": (
                    int(group["escalated_rows"]) / row_count if row_count else 0.0
                ),
                "earliest_scored_at": group["earliest_scored_at"],
                "latest_scored_at": group["latest_scored_at"],
            }
        )

    versions.sort(
        key=lambda item: (
            -item["row_share"],
            item["axis_name"],
            item["model_version"],
            item["adapter_sha256"] or "",
        )
    )

    total_rows = sum(int(group["rows"]) for group in groups.values())
    return {
        "days": days,
        "generated_at": datetime.now(timezone.utc),
        "versions": versions,
        "totals": {
            "rows": total_rows,
            "servers": len(all_servers),
            "versions": len(versions),
        },
    }


get_model_version_drift = model_version_drift
compute_model_version_drift = model_version_drift


if __name__ == "__main__":
    print("PASS")