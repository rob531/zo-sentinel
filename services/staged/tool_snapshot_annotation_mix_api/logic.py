"""Logic for the tool snapshot annotation-mix service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _is_true(value: Any) -> bool:
    """Interpret annotation hint values as booleans."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def annotation_mix(db: Session) -> Dict[str, Any]:
    """Return annotation-key distribution and read-only/destructive counts."""
    rows = db.execute(
        select(
            McpToolListSnapshot.annotations,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.observed_at,
        )
    ).all()

    total_tools = len(rows)
    key_counts: Dict[str, int] = {}
    read_only = 0
    destructive = 0

    for annotations, _tool_name, _server_id, _read_date, _observed_at in rows:
        if not isinstance(annotations, Mapping):
            continue

        for key in annotations:
            key_name = str(key)
            key_counts[key_name] = key_counts.get(key_name, 0) + 1

        if _is_true(annotations.get("readOnlyHint")):
            read_only += 1
        if _is_true(annotations.get("destructiveHint")):
            destructive += 1

    denominator = float(total_tools) if total_tools else 1.0
    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "count": count,
            "share": float(count) / denominator,
        }
        for key, count in sorted(key_counts.items())
    ]

    return {
        "total_tools": int(total_tools),
        "keys": keys,
        "read_only": int(read_only),
        "destructive": int(destructive),
    }


get_annotation_mix = annotation_mix


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    that_app = FastAPI()

    @that_app.get("/api/tools/annotation-mix")
    def annotation_mix_endpoint(db: Session = Depends(get_session)):
        return annotation_mix(db)

    that_app.dependency_overrides[get_session] = lambda: TestingSessionLocal()

    db = TestingSessionLocal()
    try:
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    tool_name="read-tool",
                    server_id=1,
                    read_date=now,
                    observed_at=now,
                    annotations={"readOnlyHint": True, "title": "Read"},
                ),
                McpToolListSnapshot(
                    id=2,
                    tool_name="write-tool",
                    server_id=1,
                    read_date=now,
                    observed_at=now,
                    annotations={"destructiveHint": True},
                ),
                McpToolListSnapshot(
                    id=3,
                    tool_name="plain-tool",
                    server_id=1,
                    read_date=now,
                    observed_at=now,
                    annotations=None,
                ),
                McpToolListSnapshot(
                    id=4,
                    tool_name="empty-tool",
                    server_id=1,
                    read_date=now,
                    observed_at=now,
                    annotations={},
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = TestClient(that_app).get("/api/tools/annotation-mix")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_tools"] == 4
    assert any(item["count"] > 0 for item in payload["keys"])
    assert payload["read_only"] + payload["destructive"] <= payload["total_tools"]
    print("PASS")