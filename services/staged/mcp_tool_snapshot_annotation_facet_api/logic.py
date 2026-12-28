"""logic.py -- annotation-facet computation for MCP tool-list snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


def _clamp_days(days: Any) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def _annotation_mapping(value: Any) -> Dict[str, Any]:
    """Return a JSON object defensively, treating malformed values as empty."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
    if isinstance(value, bytes):
        try:
            value = json.loads(value.decode("utf-8"))
        except (UnicodeDecodeError, TypeError, ValueError, json.JSONDecodeError):
            return {}
    if not isinstance(value, dict):
        return {}
    return value


def get_annotation_facets(db: Session, days: Any = 30) -> Dict[str, Any]:
    """Compute annotation coverage and facet counts for recent snapshots."""
    normalized_days = _clamp_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=normalized_days)

    snapshots = (
        db.execute(
            select(McpToolListSnapshot).where(
                McpToolListSnapshot.observed_at >= cutoff
            )
        )
        .scalars()
        .all()
    )

    key_counts: Dict[str, int] = {}
    tool_counts: Dict[str, int] = {}
    annotated_snapshots = 0

    for snapshot in snapshots:
        annotations = _annotation_mapping(snapshot.annotations)
        if not annotations:
            continue

        annotated_snapshots += 1
        tool_name = snapshot.tool_name or "unknown"
        tool_counts[tool_name] = tool_counts.get(tool_name, 0) + 1

        for key in annotations:
            normalized_key = str(key)
            key_counts[normalized_key] = key_counts.get(normalized_key, 0) + 1

    by_annotation_key = [
        {"key": key, "count": count}
        for key, count in sorted(
            key_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    top_annotated_tools = [
        {"tool_name": tool_name, "count": count}
        for tool_name, count in sorted(
            tool_counts.items(), key=lambda item: (-item[1], item[0])
        )[:25]
    ]

    total_snapshots = len(snapshots)
    coverage = (
        (annotated_snapshots / total_snapshots) * 100.0
        if total_snapshots
        else 0.0
    )

    return {
        "days": normalized_days,
        "total_snapshots": total_snapshots,
        "annotated_snapshots": annotated_snapshots,
        "annotation_coverage_pct": round(float(coverage), 2),
        "by_annotation_key": by_annotation_key,
        "top_annotated_tools": top_annotated_tools,
        "servers_annotated": len(
            {
                snapshot.server_id
                for snapshot in snapshots
                if _annotation_mapping(snapshot.annotations)
            }
        ),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


# Kept as a descriptive alias for callers that use the computation name.
compute_annotation_facets = get_annotation_facets