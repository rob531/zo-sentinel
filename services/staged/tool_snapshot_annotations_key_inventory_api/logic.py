"""logic.py -- annotation-key inventory over real MCP tool-list snapshots."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _as_annotation_dict(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes)):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        if isinstance(parsed, dict):
            return parsed
    return {}


def key_inventory(db: Session) -> Dict[str, Any]:
    """Count annotation keys and the distinct servers using each key."""
    rows = db.execute(
        select(McpToolListSnapshot.server_id, McpToolListSnapshot.annotations)
    ).all()

    counts: Counter[str] = Counter()
    servers_by_key: Dict[str, Set[Any]] = defaultdict(set)
    tools_with_annotations = 0

    for server_id, raw_annotations in rows:
        annotations = _as_annotation_dict(raw_annotations)
        if not annotations:
            continue

        tools_with_annotations += 1
        for key in annotations:
            counts[str(key)] += 1
            servers_by_key[str(key)].add(server_id)

    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "count": int(count),
            "distinct_servers": int(len(servers_by_key[key])),
        }
        for key, count in counts.items()
    ]
    keys.sort(key=lambda item: (-item["count"], item["key"]))

    return {
        "total_rows": int(len(rows)),
        "tools_with_annotations": int(tools_with_annotations),
        "keys": keys,
    }


get_key_inventory = key_inventory
annotation_key_inventory = key_inventory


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

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    tool_name="tool-a",
                    annotations={"readOnlyHint": True, "destructiveHint": False},
                    read_date=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-b",
                    tool_name="tool-b",
                    annotations={"readOnlyHint": True},
                    read_date=datetime(2025, 1, 1),
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-c",
                    tool_name="tool-c",
                    annotations=None,
                    read_date=datetime(2025, 1, 1),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/tools/annotations/key-inventory")
    def annotations_key_inventory(db: Session = Depends(get_session)):
        return key_inventory(db)

    response = TestClient(that_app).get("/api/tools/annotations/key-inventory")
    assert response.status_code == 200
    payload = response.json()
    assert payload["tools_with_annotations"] == 2
    counts = {item["key"]: item["count"] for item in payload["keys"]}
    assert counts["readOnlyHint"] == 2
    assert counts["destructiveHint"] == 1
    print("PASS")