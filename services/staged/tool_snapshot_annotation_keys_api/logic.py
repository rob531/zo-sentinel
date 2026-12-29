"""Compute annotation-key distribution from real tool-list snapshots."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


def _annotation_object(value: Any) -> Dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def annotation_keys_distribution(db: Session) -> Dict[str, Any]:
    """Return annotation-key counts and distinct server counts for all snapshots."""
    rows = db.execute(
        select(McpToolListSnapshot.annotations, McpToolListSnapshot.server_id)
    ).all()

    total_snapshots = len(rows)
    all_servers: Set[Any] = set()
    annotated_rows = 0
    key_snapshots: Dict[str, int] = {}
    key_servers: Dict[str, Set[Any]] = {}

    for annotations, server_id in rows:
        all_servers.add(server_id)
        annotation_map = _annotation_object(annotations)
        if not annotation_map:
            continue

        annotated_rows += 1
        for key in annotation_map:
            key_snapshots[key] = key_snapshots.get(key, 0) + 1
            key_servers.setdefault(key, set()).add(server_id)

    keys = [
        {
            "key": key,
            "snapshots": key_snapshots[key],
            "servers": len(key_servers[key]),
        }
        for key in sorted(key_snapshots, key=lambda item: (-key_snapshots[item], item))
    ]

    return {
        "total_snapshots": total_snapshots,
        "distinct_servers": len(all_servers),
        "annotated_rows": annotated_rows,
        "keys": keys,
    }


get_annotation_keys_distribution = annotation_keys_distribution
get_annotation_keys = annotation_keys_distribution
tool_snapshot_annotation_keys = annotation_keys_distribution
compute_annotation_keys_distribution = annotation_keys_distribution


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    read_date=datetime.now(timezone.utc),
                    server_id="server-a",
                    tool_name="tool-a",
                    annotations={
                        "readOnlyHint": True,
                        "destructiveHint": False,
                    },
                ),
                McpToolListSnapshot(
                    id=2,
                    read_date=datetime.now(timezone.utc),
                    server_id="server-b",
                    tool_name="tool-b",
                    annotations={
                        "readOnlyHint": False,
                        "idempotentHint": True,
                    },
                ),
                McpToolListSnapshot(
                    id=3,
                    read_date=datetime.now(timezone.utc),
                    server_id="server-b",
                    tool_name="tool-c",
                    annotations={},
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/tools/annotation-keys")
    def annotation_keys_endpoint(db: Session = Depends(get_session)):
        return annotation_keys_distribution(db)

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/tools/annotation-keys")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_snapshots"] == 3
    assert payload["distinct_servers"] == 2
    assert payload["annotated_rows"] == 2

    keys = {item["key"]: item for item in payload["keys"]}
    assert keys["readOnlyHint"]["snapshots"] == 2
    assert keys["readOnlyHint"]["servers"] == 2
    assert keys["destructiveHint"]["snapshots"] == 1
    assert keys["idempotentHint"]["snapshots"] == 1

    print("PASS")