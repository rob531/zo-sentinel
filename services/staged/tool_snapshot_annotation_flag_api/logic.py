"""logic.py -- annotation flag computation for tool snapshots.

Reads the real application snapshot model and computes annotation flag counts
without modifying application data.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


_FLAG_KEYS = (
    ("destructiveHint", "destructive_hint"),
    ("readOnlyHint", "read_only_hint"),
    ("idempotentHint", "idempotent_hint"),
    ("openWorldHint", "open_world_hint"),
)


def _parse_annotations(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return parsed if isinstance(parsed, Mapping) else {}
    return {}


def _is_enabled(value: Any) -> bool:
    if value is True:
        return True
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def compute_annotation_flags(db: Session) -> Dict[str, Any]:
    """Return annotation flag counts for all observed tool snapshots."""
    rows = db.execute(
        select(McpToolListSnapshot.server_id, McpToolListSnapshot.annotations)
    ).all()

    total_rows = len(rows)
    servers = {server_id for server_id, _ in rows if server_id is not None}
    counts = {camel: 0 for camel, _ in _FLAG_KEYS}
    no_annotation_rows = 0

    for _, raw_annotations in rows:
        annotations = _parse_annotations(raw_annotations)
        row_has_flag = False
        for camel, snake in _FLAG_KEYS:
            if _is_enabled(annotations.get(camel, annotations.get(snake))):
                counts[camel] += 1
                row_has_flag = True
        if not row_has_flag:
            no_annotation_rows += 1

    flags: List[Dict[str, Any]] = []
    for camel, _ in _FLAG_KEYS:
        count = counts[camel]
        flags.append(
            {
                "flag": camel,
                "count": count,
                "pct": float(count * 100 / total_rows) if total_rows else 0.0,
            }
        )

    return {
        "total_rows": total_rows,
        "servers": len(servers),
        "flags": flags,
        "no_annotation_rows": no_annotation_rows,
    }


get_annotation_flags = compute_annotation_flags
get_annotation_flag_counts = compute_annotation_flags


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    test_db.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id=1,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-1",
                annotations={"destructiveHint": True},
            ),
            McpToolListSnapshot(
                id=2,
                server_id=1,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-2",
                annotations={"destructive_hint": True},
            ),
            McpToolListSnapshot(
                id=3,
                server_id=2,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-3",
                annotations={"destructiveHint": True},
            ),
            McpToolListSnapshot(
                id=4,
                server_id=2,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-4",
                annotations={"readOnlyHint": True},
            ),
            McpToolListSnapshot(
                id=5,
                server_id=3,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-5",
                annotations={},
            ),
            McpToolListSnapshot(
                id=6,
                server_id=3,
                read_date=datetime(2024, 1, 1),
                tool_name="tool-6",
                annotations=None,
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = lambda: test_db

    @test_app.get("/api/tool-snapshots/annotation-flags")
    def annotation_flags_endpoint(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return compute_annotation_flags(db)

    result = compute_annotation_flags(test_db)
    assert result["total_rows"] == 6
    assert result["flags"][0]["flag"] == "destructiveHint"
    assert result["flags"][0]["count"] == 3
    assert result["flags"][1]["flag"] == "readOnlyHint"
    assert result["flags"][1]["count"] == 1
    assert result["no_annotation_rows"] == 2

    test_db.close()
    test_engine.dispose()
    print("PASS")