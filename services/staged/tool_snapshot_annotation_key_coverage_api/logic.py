"""Logic for tool snapshot annotation-key coverage."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping
from datetime import date
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_object(value: Any) -> Mapping[str, Any]:
    """Normalize JSON/JSONB/text annotation values to a mapping."""
    if isinstance(value, Mapping):
        return value

    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", errors="replace")

    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        if isinstance(decoded, Mapping):
            return decoded

    return {}


def annotation_key_coverage(db: Session) -> Dict[str, Any]:
    """Report annotation-key frequency across all tool-list snapshots."""
    values = db.execute(
        select(McpToolListSnapshot.annotations)
    ).scalars().all()

    counts: Counter[str] = Counter()
    snapshots_with_annotations = 0

    for value in values:
        annotations = _annotation_object(value)
        if annotations:
            snapshots_with_annotations += 1
            counts.update(str(key) for key in annotations.keys())

    total_snapshots = len(values)
    annotation_keys: List[Dict[str, Any]] = []
    for key, count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        pct = round((count / total_snapshots) * 100, 2) if total_snapshots else 0.0
        annotation_keys.append({"key": key, "count": count, "pct": pct})

    return {
        "annotation_keys": annotation_keys,
        "total_snapshots": total_snapshots,
        "snapshots_with_annotations": snapshots_with_annotations,
        "distinct_keys": len(counts),
    }


get_annotation_key_coverage = annotation_key_coverage


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    db.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id=1,
                tool_name="read_file",
                read_date=date(2025, 1, 1),
                annotations={"readOnlyHint": True},
            ),
            McpToolListSnapshot(
                id=2,
                server_id=1,
                tool_name="write_file",
                read_date=date(2025, 1, 1),
                annotations={"readOnlyHint": True},
            ),
            McpToolListSnapshot(
                id=3,
                server_id=1,
                tool_name="list_files",
                read_date=date(2025, 1, 1),
                annotations={},
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tool-snapshots/annotation-key-coverage")
    def coverage(session=Depends(get_session)):
        return annotation_key_coverage(session)

    result = annotation_key_coverage(db)
    assert result["total_snapshots"] == 3
    assert result["snapshots_with_annotations"] == 2
    assert result["distinct_keys"] == 1
    assert result["annotation_keys"] == [
        {"key": "readOnlyHint", "count": 2, "pct": 66.67}
    ]
    print("PASS")