from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from typing import Any


def _walk(value: Any):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _contains(value: Any, expected: Any) -> bool:
    for item in _walk(value):
        if item == expected:
            return True
        if isinstance(item, str) and isinstance(expected, str) and expected in item:
            return True
    return False


def _key_values(value: Any, *needles: str) -> list[Any]:
    found: list[Any] = []
    for item in _walk(value):
        if not isinstance(item, dict):
            continue
        for key, child in item.items():
            normalized = key.lower().replace("_", "")
            if all(needle in normalized for needle in needles):
                found.append(child)
    return found


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpHandshakeReading, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-known",
            read_date=date(2026, 12, 28),
            tool_name="search_docs",
            title="Search documentation",
            description="Search the documentation corpus.",
            param_names=["api_key", "query"],
            annotations={
                "required": ["api_key"],
                "optional": ["query"],
                "readOnlyHint": True,
                "destructiveHint": False,
            },
            tool_sha256="a" * 64,
            source="mcp",
            observed_at=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-known",
            read_date=date(2026, 12, 28),
            tool_name="read_status",
            title="Read status",
            description="Read service status.",
            param_names=["api_key"],
            annotations={
                "required": ["api_key"],
                "optional": [],
                "readOnlyHint": True,
                "destructiveHint": False,
            },
            tool_sha256="b" * 64,
            source="mcp",
            observed_at=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-known",
            read_date=date(2026, 12, 28),
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-06-18",
            server_name="Known server",
            server_version="1.0.0",
            instructions="Use read-only operations where possible.",
            capabilities={"tools": {"listChanged": False}},
            www_auth=None,
            tool_count=2,
            tools_sha256="c" * 64,
            source="mcp",
            observed_at=datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc),
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/asks/srv-known")
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body, dict), body
        assert body.get("server_id") == "srv-known", body
        assert _contains(body, "search_docs"), body
        assert _contains(body, "read_status"), body
        assert _contains(body, "api_key"), body
        assert _contains(body, "query"), body

        tool_counts = _key_values(body, "tool", "count")
        assert tool_counts, body
        assert any(value == 2 for value in tool_counts), body

        unknown_response = client.get("/api/asks/srv-unknown")
        assert unknown_response.status_code == 200, unknown_response.text
        unknown_body = unknown_response.json()
        assert isinstance(unknown_body, dict), unknown_body
        assert unknown_body.get("server_id") == "srv-unknown", unknown_body
        assert not _contains(unknown_body, "search_docs"), unknown_body
        assert not _contains(unknown_body, "read_status"), unknown_body

        unknown_counts = _key_values(unknown_body, "tool", "count")
        assert unknown_counts, unknown_body
        assert any(value is None for value in unknown_counts), unknown_body
        assert all(value != 0 for value in unknown_counts), unknown_body

    engine.dispose()
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)