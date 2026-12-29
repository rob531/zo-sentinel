"""Logic for computing annotation-key statistics from MCP tool-list snapshots."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from types import SimpleNamespace
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_object(value: Any) -> Mapping[str, Any] | None:
    """Return a JSON annotation object, or None when no usable object exists."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    if isinstance(value, Mapping):
        return value
    return None


def _is_true(value: Any) -> bool:
    """Interpret boolean true and the string form of true equivalently."""
    if isinstance(value, bool):
        return value
    return isinstance(value, str) and value.strip().lower() == "true"


def _compute_snapshot_stats(rows: Sequence[Any]) -> Dict[str, Any]:
    """Compute the response payload from snapshot rows."""
    total_snapshots = len(rows)
    distinct_tools = len({getattr(row, "tool_name", None) for row in rows})
    without_annotations = 0
    destructive_hint_true = 0
    key_snapshots: Dict[str, int] = {}
    key_servers: Dict[str, set[Any]] = {}

    for row in rows:
        annotations = _annotation_object(getattr(row, "annotations", None))
        if not annotations:
            without_annotations += 1
            continue

        for key in annotations:
            key_snapshots[key] = key_snapshots.get(key, 0) + 1
            key_servers.setdefault(key, set()).add(getattr(row, "server_id", None))

        if _is_true(annotations.get("destructiveHint")):
            destructive_hint_true += 1

    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "snapshots": key_snapshots[key],
            "servers": len(key_servers.get(key, set())),
        }
        for key in sorted(key_snapshots)
    ]

    return {
        "total_snapshots": total_snapshots,
        "distinct_tools": distinct_tools,
        "keys": keys,
        "without_annotations": without_annotations,
        "destructive_hint_true": destructive_hint_true,
    }


def get_annotations_keys(db: Session) -> Dict[str, Any]:
    """Compute annotation-key statistics from the real snapshot table."""
    rows = list(
        db.execute(select(McpToolListSnapshot)).scalars().all()
    )
    return _compute_snapshot_stats(rows)


# Keep common service-layer call names available to thin routers.
annotations_keys_summary = get_annotations_keys
compute_annotations_keys = get_annotations_keys
get_snapshot_annotations_keys = get_annotations_keys


if __name__ == "__main__":
    _test_rows = [
        SimpleNamespace(
            server_id=1,
            tool_name="alpha",
            annotations={"readOnlyHint": True},
        ),
        SimpleNamespace(
            server_id=1,
            tool_name="beta",
            annotations={"destructiveHint": True},
        ),
        SimpleNamespace(
            server_id=2,
            tool_name="alpha",
            annotations={"readOnlyHint": False, "destructiveHint": True},
        ),
        SimpleNamespace(
            server_id=2,
            tool_name="beta",
            annotations=None,
        ),
    ]
    _result = _compute_snapshot_stats(_test_rows)
    assert _result["total_snapshots"] == 4
    assert _result["without_annotations"] == 1
    assert _result["destructive_hint_true"] == 2
    assert _result["distinct_tools"] == 2
    assert any(
        item["key"] == "readOnlyHint" and item["snapshots"] == 2
        for item in _result["keys"]
    )
    print("PASS")