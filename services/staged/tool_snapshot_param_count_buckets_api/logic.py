"""logic.py -- the service's data/computation layer (one concern, one file).

Computes parameter-count buckets over real MCP tool-list snapshots using the
application's SQLAlchemy session and ORM models.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot


_BUCKET_LABELS = ("0", "1-3", "4-7", "8-15", "16+")
_BUCKET_BOUNDS = ((0, 0), (1, 3), (4, 7), (8, 15), (16, None))


def _param_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return 0
    return len(value) if isinstance(value, list) else 0


def _bucket_for(count: int) -> str:
    for label, (lower, upper) in zip(_BUCKET_LABELS, _BUCKET_BOUNDS):
        if count >= lower and (upper is None or count <= upper):
            return label
    return "16+"


def tool_snapshot_param_count_buckets(db: Session) -> Dict[str, Any]:
    """Bucket tool snapshots by the number of names in param_names."""
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
        )
    ).all()

    tools_by_bucket = {label: 0 for label in _BUCKET_LABELS}
    servers_by_bucket: Dict[str, set[Any]] = {
        label: set() for label in _BUCKET_LABELS
    }
    all_servers = set()
    total_params = 0

    for server_id, param_names in rows:
        count = _param_count(param_names)
        bucket = _bucket_for(count)
        tools_by_bucket[bucket] += 1
        servers_by_bucket[bucket].add(server_id)
        all_servers.add(server_id)
        total_params += count

    buckets: List[Dict[str, Any]] = [
        {
            "bucket": label,
            "tools": tools_by_bucket[label],
            "servers": len(servers_by_bucket[label]),
        }
        for label in _BUCKET_LABELS
    ]
    total_tools = len(rows)

    return {
        "buckets": buckets,
        "total_tools": total_tools,
        "total_servers": len(all_servers),
        "mean_params_per_tool": (
            total_params / total_tools if total_tools else 0.0
        ),
    }


def get_tool_snapshot_param_count_buckets(
    db: Session,
) -> Dict[str, Any]:
    """Compatibility alias for the public bucket computation."""
    return tool_snapshot_param_count_buckets(db)


def _main() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    test_session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = test_session_factory()

    snapshots = (
        ("tool-zero", 1, []),
        ("tool-two", 2, ["alpha", "beta"]),
        ("tool-five", 3, ["a", "b", "c", "d", "e"]),
        (
            "tool-twenty",
            4,
            [f"param-{index}" for index in range(20)],
        ),
    )
    for snapshot_id, (tool_name, server_id, param_names) in enumerate(
        snapshots, start=1
    ):
        session.add(
            McpToolListSnapshot(
                id=snapshot_id,
                server_id=server_id,
                read_date=datetime.now(timezone.utc),
                tool_name=tool_name,
                title=tool_name,
                description=None,
                param_names=param_names,
                annotations=None,
                tool_sha256=None,
                source="self-test",
                observed_at=datetime.now(timezone.utc),
            )
        )
    session.commit()

    that_app = FastAPI()

    @that_app.get("/api/tool-snapshots/param-count-buckets")
    def param_count_buckets(db: Session = Depends(get_session)):
        return tool_snapshot_param_count_buckets(db)

    def override_get_session():
        yield session

    that_app.dependency_overrides[get_session] = override_get_session

    try:
        with TestClient(that_app) as client:
            response = client.get(
                "/api/tool-snapshots/param-count-buckets"
            )
            assert response.status_code == 200, response.text
            payload = response.json()

        expected = {
            "0": 1,
            "1-3": 1,
            "4-7": 1,
            "8-15": 0,
            "16+": 1,
        }
        actual = {
            item["bucket"]: item["tools"] for item in payload["buckets"]
        }
        assert actual == expected, actual
        assert payload["total_tools"] == 4, payload
        assert payload["total_servers"] == 4, payload
        assert payload["mean_params_per_tool"] == 6.75, payload
    finally:
        session.close()
        engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _main()