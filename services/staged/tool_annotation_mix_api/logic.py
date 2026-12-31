"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


_ANNOTATION_FLAGS = ("read_only", "destructive", "idempotent", "open_world")


def _parse_annotations(value: Any) -> Any:
    """Return a JSON annotations value, treating malformed data as empty."""
    if value is None:
        return {}
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
    return {}


def _is_empty_annotations(value: Any) -> bool:
    parsed = _parse_annotations(value)
    return parsed is None or parsed == {} or parsed == []


def _compute_mix(
    rows: Iterable[Tuple[Optional[str], Any]], days: int
) -> Dict[str, Any]:
    total_tools = 0
    flag_counts = {flag: 0 for flag in _ANNOTATION_FLAGS}
    source_totals: Dict[str, int] = {}
    source_unannotated: Dict[str, int] = {}

    for source, raw_annotations in rows:
        total_tools += 1
        source_name = source or "unknown"
        source_totals[source_name] = source_totals.get(source_name, 0) + 1

        annotations = _parse_annotations(raw_annotations)
        if isinstance(annotations, dict):
            for flag in _ANNOTATION_FLAGS:
                if annotations.get(flag) is True:
                    flag_counts[flag] += 1

        if _is_empty_annotations(raw_annotations):
            source_unannotated[source_name] = source_unannotated.get(source_name, 0) + 1

    def percentage(count: int) -> float:
        if total_tools == 0:
            return 0.0
        return round((count / total_tools) * 100, 2)

    flags = [
        {"flag": flag, "count": flag_counts[flag], "pct": percentage(flag_counts[flag])}
        for flag in _ANNOTATION_FLAGS
    ]
    unannotated_count = sum(source_unannotated.values())

    by_source = [
        {
            "source": source,
            "total": source_totals[source],
            "unannotated": source_unannotated.get(source, 0),
        }
        for source in sorted(source_totals)
    ]

    return {
        "days": days,
        "total_tools": total_tools,
        "flags": flags,
        "unannotated": {
            "count": unannotated_count,
            "pct": percentage(unannotated_count),
        },
        "by_source": by_source,
    }


def annotation_mix(db: Session, days: int) -> Dict[str, Any]:
    """Compute annotation coverage for snapshots from the last ``days`` days."""
    window_days = max(1, int(days))
    cutoff = date.today() - timedelta(days=window_days)

    rows = db.execute(
        select(McpToolListSnapshot.source, McpToolListSnapshot.annotations)
        .where(McpToolListSnapshot.read_date >= cutoff)
    ).all()

    return _compute_mix(
        ((row.source, row.annotations) for row in rows),
        window_days,
    )


def get_annotation_mix(db: Session, days: int) -> Dict[str, Any]:
    """Compatibility name for callers that use a ``get_*`` service helper."""
    return annotation_mix(db, days)


def calculate_annotation_mix(db: Session, days: int) -> Dict[str, Any]:
    """Compatibility name for callers that use a calculation helper."""
    return annotation_mix(db, days)


def _self_test() -> None:
    rows = [
        ("registry", {"read_only": True}),
        ("registry", {"read_only": True}),
        ("registry", {"destructive": True}),
        ("marketplace", {}),
        ("marketplace", None),
    ]
    result = _compute_mix(rows, 30)

    assert result["total_tools"] == 5
    assert {item["flag"]: item["count"] for item in result["flags"]}["read_only"] == 2
    assert result["unannotated"]["count"] == 2
    assert len(result["by_source"]) == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()