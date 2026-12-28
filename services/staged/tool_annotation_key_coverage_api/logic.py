"""logic.py -- annotation-key coverage computation for MCP tool snapshots."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


def _json_value(value: Any) -> Any:
    """Decode JSON columns that may be returned as text or bytes."""
    if value is None:
        return None
    if isinstance(value, (dict, list, int, float, bool)):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _annotation_mapping(value: Any) -> Dict[str, Any]:
    decoded = _json_value(value)
    if isinstance(decoded, dict):
        return {str(key): item for key, item in decoded.items()}
    return {}


def _parameter_names(value: Any) -> List[str]:
    decoded = _json_value(value)
    if isinstance(decoded, list):
        return [str(item) for item in decoded if item is not None]
    if isinstance(decoded, dict):
        return [str(item) for item in decoded.keys() if item is not None]
    return []


def annotation_key_coverage(db: Session) -> Dict[str, Any]:
    """Compute annotation-key and parameter-name coverage for tool snapshots."""
    rows = db.execute(
        select(
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.param_names,
        )
    ).all()

    annotation_counts: Counter[str] = Counter()
    parameter_counts: Counter[str] = Counter()
    with_annotations = 0

    for annotations, param_names in rows:
        annotation_map = _annotation_mapping(annotations)
        if annotation_map:
            with_annotations += 1
            annotation_counts.update(annotation_map.keys())

        parameter_counts.update(_parameter_names(param_names))

    tools = len(rows)
    annotation_keys = [
        {"key": key, "tools": int(count)}
        for key, count in sorted(
            annotation_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    top_param_names = [
        {"name": name, "tools": int(count)}
        for name, count in sorted(
            parameter_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "tools": tools,
        "with_annotations": with_annotations,
        "without_annotations": tools - with_annotations,
        "annotation_keys": annotation_keys,
        "distinct_param_names": len(parameter_counts),
        "top_param_names": top_param_names,
    }


# Keep the computation available under the conventional service-function name.
compute_annotation_key_coverage = annotation_key_coverage
get_annotation_key_coverage = annotation_key_coverage


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as db:
        db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="search",
                    read_date="2026-01-01",
                    annotations={"destructiveHint": False, "readOnlyHint": True},
                    param_names=["query", "limit"],
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    tool_name="write",
                    read_date="2026-01-01",
                    annotations={"idempotentHint": True},
                    param_names=["query", "cursor"],
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-b",
                    tool_name="read",
                    read_date="2026-01-01",
                    annotations=None,
                    param_names=["path"],
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-b",
                    tool_name="list",
                    read_date="2026-01-01",
                    annotations={},
                    param_names=["path"],
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/tools/annotation-key-coverage")
    def annotation_key_coverage_endpoint(db: Session = Depends(get_session)):
        return annotation_key_coverage(db)

    with TestSession() as db:
        result = annotation_key_coverage(db)

    assert result["tools"] == 4
    assert result["with_annotations"] == 2
    assert result["without_annotations"] == 2
    assert result["annotation_keys"]
    assert result["distinct_param_names"] == 4
    print("PASS")