"""Logic for profiling the shape of MCP handshake capability blobs."""

from __future__ import annotations

from collections import Counter
import json
from typing import Any, Dict, Iterable, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading


KeySet = Tuple[str, ...]


def _parse_capabilities(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _key_set(value: Dict[str, Any]) -> KeySet:
    return tuple(sorted(str(key) for key in value.keys()))


def capabilities_shape(db: Session) -> Dict[str, Any]:
    """Return aggregate statistics for MCP handshake capability blobs."""
    rows = db.execute(
        select(McpHandshakeReading.capabilities, McpHandshakeReading.tool_count)
    ).all()

    total = len(rows)
    with_capabilities = 0
    top_level_counts: Counter[str] = Counter()
    key_set_counts: Counter[KeySet] = Counter()
    tools_advertised_no_tool_count = 0

    for raw_capabilities, tool_count in rows:
        if raw_capabilities is None:
            continue

        with_capabilities += 1
        capabilities = _parse_capabilities(raw_capabilities)
        keys = _key_set(capabilities)

        top_level_counts.update(keys)
        key_set_counts[keys] += 1
        if "tools" in capabilities and tool_count == 0:
            tools_advertised_no_tool_count += 1

    common_key_sets: List[Dict[str, Any]] = [
        {"keys": list(keys), "count": int(count)}
        for keys, count in sorted(
            key_set_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )[:20]
    ]

    return {
        "total": int(total),
        "with_capabilities": int(with_capabilities),
        "without_capabilities": int(total - with_capabilities),
        "top_level_key_counts": [
            {"key": key, "count": int(count)}
            for key, count in sorted(
                top_level_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )
        ],
        "common_key_sets": common_key_sets,
        "tools_advertised_no_tool_count": int(tools_advertised_no_tool_count),
    }


def get_capabilities_shape(db: Session) -> Dict[str, Any]:
    return capabilities_shape(db)


def compute_capabilities_shape(db: Session) -> Dict[str, Any]:
    return capabilities_shape(db)


def handshake_capabilities_shape(db: Session) -> Dict[str, Any]:
    return capabilities_shape(db)


def _self_test() -> None:
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as OrmSession
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(bind=engine, checkfirst=True)
    session_factory = OrmSession

    with session_factory(engine) as db:
        db.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    capabilities={"tools": {}},
                    tool_count=0,
                    read_date=datetime(2025, 1, 1),
                    server_id="self-test-1",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpHandshakeReading(
                    id=2,
                    capabilities={"tools": {}, "resources": {}},
                    tool_count=2,
                    read_date=datetime(2025, 1, 1),
                    server_id="self-test-2",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpHandshakeReading(
                    id=3,
                    capabilities=None,
                    tool_count=0,
                    read_date=datetime(2025, 1, 1),
                    server_id="self-test-3",
                    observed_at=datetime(2025, 1, 1),
                ),
                McpHandshakeReading(
                    id=4,
                    capabilities={},
                    tool_count=0,
                    read_date=datetime(2025, 1, 1),
                    server_id="self-test-4",
                    observed_at=datetime(2025, 1, 1),
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()

    def override_get_session():
        with session_factory(engine) as db:
            yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/handshake/capabilities-shape")
    def capabilities_shape_endpoint(db: OrmSession = Depends(get_session)):
        return capabilities_shape(db)

    with TestClient(that_app) as client:
        response = client.get("/api/handshake/capabilities-shape")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["with_capabilities"] == 3
        assert payload["without_capabilities"] == 1
        assert payload["tools_advertised_no_tool_count"] >= 1

    print("PASS")


if __name__ == "__main__":
    _self_test()