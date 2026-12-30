"""logic.py -- tool parameter name frequency computation over the real app database."""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


def _param_names(value: Any) -> List[str]:
    """Return the valid string elements from a JSON parameter-name list."""
    if value is None:
        return []

    if isinstance(value, (bytes, bytearray)):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return []

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []

    if not isinstance(value, (list, tuple)):
        return []

    return [item for item in value if isinstance(item, str)]


def _compute_top_param_names(db: Session, limit: int) -> Dict[str, Any]:
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.param_names,
        )
        .where(McpToolListSnapshot.param_names.is_not(None))
    ).all()

    counts: Counter[str] = Counter()
    servers: Dict[str, Set[Any]] = defaultdict(set)

    for server_id, raw_param_names in rows:
        for param_name in _param_names(raw_param_names):
            counts[param_name] += 1
            servers[param_name].add(server_id)

    bounded_limit = max(0, min(int(limit), 200))
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    top = [
        {
            "param_name": param_name,
            "count": int(count),
            "server_count": len(servers[param_name]),
        }
        for param_name, count in ordered[:bounded_limit]
    ]

    return {
        "limit": bounded_limit,
        "total_params": int(sum(counts.values())),
        "distinct_params": int(len(counts)),
        "top": top,
    }


def get_top_param_names(
    db: Session = Depends(get_session),
    limit: int = 25,
) -> Dict[str, Any]:
    """Return the most frequent MCP tool parameter names across all snapshots."""
    return _compute_top_param_names(db, limit)


# Kept as a small compatibility alias for callers using the shorter name.
top_param_names = get_top_param_names


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/tools/param-names")
    def param_names_endpoint(
        limit: int = 25,
        session: Session = Depends(get_session),
    ):
        return get_top_param_names(session, limit)

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=101,
                    read_date=now,
                    tool_name="tool_one",
                    param_names=["cursor"],
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=102,
                    read_date=now,
                    tool_name="tool_two",
                    param_names=["cursor"],
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=101,
                    read_date=now,
                    tool_name="tool_three",
                    param_names=["cursor", "limit"],
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=103,
                    read_date=now,
                    tool_name="tool_four",
                    param_names=[],
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/tools/param-names")
    assert response.status_code == 200
    payload = response.json()
    assert payload["distinct_params"] == 2
    assert payload["top"]
    assert payload["top"][0]["param_name"] == "cursor"
    assert payload["top"][0]["count"] == 3
    assert payload["top"][0]["server_count"] == 2
    print("PASS")