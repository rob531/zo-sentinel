"""Acceptance self-test for the first-contact replay API."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from typing import Any


def _contains(value: Any, expected: Any) -> bool:
    if isinstance(value, dict):
        return any(_contains(item, expected) for item in value.values())
    if isinstance(value, list):
        return any(_contains(item, expected) for item in value)
    return value == expected


def _lists(value: Any) -> list[list[Any]]:
    found: list[list[Any]] = []
    if isinstance(value, list):
        found.append(value)
        for item in value:
            found.extend(_lists(item))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_lists(item))
    return found


def _has_blank(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_has_blank(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_blank(item) for item in value)
    return value is None or value == ""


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
    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    session = TestingSession()
    try:
        session.add(
            McpHandshakeReading(
                server_id="srv-known",
                read_date=date(2026, 12, 21),
                init_status="ok",
                tools_status="ok",
                protocol_version="2024-11-05",
                server_name="Replay Server",
                server_version="1.2.3",
                instructions="Use the available tools carefully.",
                capabilities={"tools": {"listChanged": True}},
                tool_count=2,
                tools_sha256="tools-sha",
                source="acceptance",
                observed_at=datetime(2026, 12, 21, 9, 0, 0),
            )
        )
        session.add(
            McpToolListSnapshot(
                server_id="srv-known",
                read_date=date(2026, 12, 21),
                tool_name="alpha",
                title="Alpha Tool",
                description="First recorded tool.",
                param_names=["query"],
                annotations={"readOnly": True},
                tool_sha256="alpha-sha",
                source="acceptance",
                observed_at=datetime(2026, 12, 21, 9, 0, 1),
            )
        )
        session.add(
            McpToolListSnapshot(
                server_id="srv-known",
                read_date=date(2026, 12, 21),
                tool_name="beta",
                title="Beta Tool",
                description="Second recorded tool.",
                param_names=[],
                annotations={"readOnly": False},
                tool_sha256="beta-sha",
                source="acceptance",
                observed_at=datetime(2026, 12, 21, 9, 0, 2),
            )
        )
        session.commit()
    finally:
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
        response = client.get("/api/first-contact/srv-known")
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body, dict), body
        assert _contains(body, "srv-known"), body
        assert _contains(body, "alpha"), body
        assert _contains(body, "beta"), body
        assert _contains(body, "Replay Server"), body
        assert _contains(body, "2024-11-05"), body

        ordered_lists = [
            candidate
            for candidate in _lists(body)
            if _contains(candidate, "alpha") and _contains(candidate, "beta")
        ]
        assert ordered_lists, body
        encoded = json.dumps(ordered_lists[0])
        assert encoded.find('"alpha"') < encoded.find('"beta"'), encoded

        unknown = client.get("/api/first-contact/srv-unknown")
        assert unknown.status_code == 200, unknown.text
        unknown_body = unknown.json()
        assert isinstance(unknown_body, dict), unknown_body
        assert "UNKNOWN" in json.dumps(unknown_body).upper(), unknown_body
        assert not _has_blank(unknown_body), unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)