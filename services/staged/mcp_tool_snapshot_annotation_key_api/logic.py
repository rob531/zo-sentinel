"""Logic for the MCP tool snapshot annotation key API."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


EMPTY_ANNOTATIONS_KEY = "__empty__"


def _annotation_object(value: Any) -> Dict[str, Any] | None:
    """Return an annotation object when the stored value contains one."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return None
        if isinstance(decoded, dict):
            return decoded
    return None


def annotation_key_counts(db: Session) -> Dict[str, Any]:
    """Count snapshots carrying each annotation key and the empty-object count."""
    values = db.execute(select(McpToolListSnapshot.annotations)).all()
    counts: Dict[str, int] = {}
    empty_count = 0

    for (annotations,) in values:
        annotation_object = _annotation_object(annotations)
        if annotation_object is None:
            continue
        if not annotation_object:
            empty_count += 1
            continue
        for key in annotation_object:
            counts[key] = counts.get(key, 0) + 1

    groups: List[Dict[str, Any]] = [
        {"key": key, "count": count}
        for key, count in counts.items()
    ]
    groups.append({"key": EMPTY_ANNOTATIONS_KEY, "count": empty_count})
    groups.sort(key=lambda group: (-group["count"], group["key"]))

    return {
        "total_snapshots": len(values),
        "keys": groups,
    }


def annotation_key_histogram(db: Session) -> Dict[str, Any]:
    """Compatibility name for the annotation key histogram."""
    return annotation_key_counts(db)


def get_annotation_key_counts(db: Session) -> Dict[str, Any]:
    """Compatibility name for the annotation key counts."""
    return annotation_key_counts(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine("sqlite:///:memory:")
    McpToolListSnapshot.__table__.create(engine)
    local_session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc)
    local_session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-1",
                read_date=now,
                tool_name="tool_one",
                annotations={"readOnly": True},
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-1",
                read_date=now,
                tool_name="tool_two",
                annotations={"destructiveHint": True, "readOnly": True},
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-1",
                read_date=now,
                tool_name="tool_three",
                annotations={},
            ),
        ]
    )
    local_session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/annotations/keys")
    def annotation_keys(session: Session = Depends(get_session)):
        return annotation_key_counts(session)

    that_app.dependency_overrides[get_session] = lambda: local_session

    result = annotation_key_counts(local_session)
    key_counts = {group["key"]: group["count"] for group in result["keys"]}
    assert result["total_snapshots"] == 3
    assert key_counts["readOnly"] == 2
    assert key_counts["destructiveHint"] == 1
    assert key_counts[EMPTY_ANNOTATIONS_KEY] == 1

    local_session.close()
    engine.dispose()
    print("PASS")