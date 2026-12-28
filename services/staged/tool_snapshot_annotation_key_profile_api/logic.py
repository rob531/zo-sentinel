"""logic.py -- annotation key profiling over real MCP tool snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_value(row: Any) -> Any:
    if isinstance(row, dict):
        return row.get("annotations")
    if isinstance(row, McpToolListSnapshot):
        return row.annotations
    if hasattr(row, "annotations"):
        return row.annotations
    if isinstance(row, (tuple, list)) and len(row) >= 2:
        return row[1]
    return None


def _server_value(row: Any) -> Any:
    if isinstance(row, dict):
        return row.get("server_id")
    if isinstance(row, McpToolListSnapshot):
        return row.server_id
    if hasattr(row, "server_id"):
        return row.server_id
    if isinstance(row, (tuple, list)) and row:
        return row[0]
    return None


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        if isinstance(decoded, dict):
            return decoded
    return {}


def compute_annotation_key_profile(rows: Iterable[Any]) -> dict:
    """Return annotation-key frequencies for the supplied snapshot rows."""
    counts: dict[str, int] = {}
    servers: set[Any] = set()
    total_tools = 0

    for row in rows:
        annotations = _as_mapping(_annotation_value(row))
        if not annotations:
            continue

        total_tools += 1
        server_id = _server_value(row)
        if server_id is not None:
            servers.add(server_id)

        for key in annotations:
            counts[str(key)] = counts.get(str(key), 0) + 1

    return {
        "total_tools": total_tools,
        "keys": [
            {"key": key, "tool_count": counts[key], "pct": round(counts[key] / total_tools * 100, 2)}
            for key in sorted(counts)
        ] if total_tools else [],
        "servers_with_annotations": len(servers),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_annotation_rows(db: Session, limit: int = 200) -> list[McpToolListSnapshot]:
    """Read non-null annotation rows from the real application table."""
    statement = (
        select(McpToolListSnapshot)
        .where(McpToolListSnapshot.annotations.is_not(None))
        .limit(max(0, int(limit)))
    )
    return list(db.execute(statement).scalars().all())


def load_annotation_key_profile(db: Session, limit: int = 200) -> dict:
    """Read and profile annotation rows from the application database."""
    return compute_annotation_key_profile(fetch_annotation_rows(db, limit))


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    db = SessionLocal()

    db.add_all(
        [
            McpToolListSnapshot(
                server_id="server-a",
                tool_name="read-tool",
                annotations={"readOnlyHint": True, "title": "Read"},
                param_names=[],
                read_date=datetime.now(timezone.utc),
            ),
            McpToolListSnapshot(
                server_id="server-b",
                tool_name="delete-tool",
                annotations={"destructiveHint": True, "title": "Delete"},
                param_names=[],
                read_date=datetime.now(timezone.utc),
            ),
            McpToolListSnapshot(
                server_id="server-c",
                tool_name="plain-tool",
                annotations=None,
                param_names=[],
                read_date=datetime.now(timezone.utc),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/tools/annotation-key-profile")
    def annotation_key_profile(
        limit: int = 200,
        session: Session = Depends(get_session),
    ) -> dict:
        return load_annotation_key_profile(session, limit)

    that_app.dependency_overrides[get_session] = lambda: db
    response = TestClient(that_app).get("/api/tools/annotation-key-profile")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tools"] == 2
    keys = {item["key"]: item["tool_count"] for item in payload["keys"]}
    assert keys["readOnlyHint"] == 1
    assert keys["destructiveHint"] == 1
    assert "plain-tool" not in payload["keys"]
    assert payload["servers_with_annotations"] == 2

    print("PASS")