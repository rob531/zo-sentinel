"""Data and computation layer for MCP tool annotation-key inventory."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_mapping(value: Any) -> Dict[str, Any]:
    """Return an annotation object from a mapping or JSON object string."""
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        if isinstance(decoded, dict):
            return decoded
    return {}


def annotation_key_inventory(db: Session) -> Dict[str, Any]:
    """Inventory top-level MCP tool annotation keys and their values."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.annotations,
        )
    ).all()

    key_servers: Dict[str, Set[Any]] = defaultdict(set)
    key_tool_rows: Dict[str, int] = defaultdict(int)
    key_values: Dict[str, Dict[bool, int]] = defaultdict(lambda: defaultdict(int))
    all_servers: Set[Any] = set()

    for server_id, _tool_name, annotations in rows:
        all_servers.add(server_id)
        annotations_map = _annotation_mapping(annotations)
        for key, value in annotations_map.items():
            key_tool_rows[key] += 1
            key_servers[key].add(server_id)
            if isinstance(value, bool):
                key_values[key][value] += 1

    keys = []
    for key in sorted(key_tool_rows):
        values = [
            {"value": value, "count": int(key_values[key][value])}
            for value in (False, True)
            if key_values[key].get(value, 0)
        ]
        keys.append(
            {
                "key": key,
                "tool_rows": int(key_tool_rows[key]),
                "servers": int(len(key_servers[key])),
                "values": values,
            }
        )

    return {
        "total_tool_rows": int(len(rows)),
        "servers": int(len(all_servers)),
        "keys": keys,
    }


# Keep common service-layer naming available to thin routers.
build_annotation_key_inventory = annotation_key_inventory
get_annotation_key_inventory = annotation_key_inventory


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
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
    SessionLocal = sessionmaker(bind=engine)

    seed_session = SessionLocal()
    seed_session.add_all(
        [
            McpToolListSnapshot(
                server_id="server-a",
                tool_name="read_tool",
                annotations='{"readOnlyHint": true}',
                read_date="2025-01-01",
            ),
            McpToolListSnapshot(
                server_id="server-a",
                tool_name="write_tool",
                annotations='{"readOnlyHint": false}',
                read_date="2025-01-01",
            ),
            McpToolListSnapshot(
                server_id="server-b",
                tool_name="delete_tool",
                annotations='{"destructiveHint": true}',
                read_date="2025-01-01",
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    local_app = FastAPI()

    @local_app.get("/api/tools/annotation-keys")
    def annotation_keys(db: Session = Depends(get_session)):
        return annotation_key_inventory(db)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/tools/annotation-keys")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tool_rows"] == 3
    read_only = next(item for item in payload["keys"] if item["key"] == "readOnlyHint")
    assert read_only["tool_rows"] == 2
    assert next(item for item in read_only["values"] if item["value"] is True)["count"] == 1
    print("PASS")