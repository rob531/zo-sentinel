"""Acceptance self-test for the tool_annotation_mix_api service."""
from __future__ import annotations

import sys
from datetime import date


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv-a",
                read_date=date.today(),
                tool_name="read_tool",
                title="Read tool",
                description="A read-only tool",
                param_names=[],
                annotations={"read_only": True},
                tool_sha256="sha-1",
                source="alpha",
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv-a",
                read_date=date.today(),
                tool_name="read_tool_2",
                title="Another read tool",
                description="Another read-only tool",
                param_names=[],
                annotations={"read_only": True},
                tool_sha256="sha-2",
                source="alpha",
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv-b",
                read_date=date.today(),
                tool_name="delete_tool",
                title="Delete tool",
                description="A destructive tool",
                param_names=[],
                annotations={"destructive": True},
                tool_sha256="sha-3",
                source="beta",
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv-b",
                read_date=date.today(),
                tool_name="plain_tool",
                title="Plain tool",
                description="A tool without annotations",
                param_names=[],
                annotations={},
                tool_sha256="sha-4",
                source="beta",
            ),
            McpToolListSnapshot(
                id=5,
                server_id="srv-a",
                read_date=date.today(),
                tool_name="plain_tool_2",
                title="Another plain tool",
                description="Another tool without annotations",
                param_names=[],
                annotations={},
                tool_sha256="sha-5",
                source="alpha",
            ),
        ]
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/tools/annotation-mix?days=30")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_tools"] == 5, body
    assert body["unannotated"]["count"] == 2, body
    flags = {item["flag"]: item for item in body["flags"]}
    assert "read_only" in flags, body
    assert flags["read_only"]["count"] == 2, body
    assert len(body["by_source"]) == 2, body
    assert {item["source"] for item in body["by_source"]} == {"alpha", "beta"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)