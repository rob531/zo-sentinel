"""Acceptance self-test for the action_safety_facts_api service."""
from __future__ import annotations

import json
import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    observed_at = datetime.now(timezone.utc)
    session = testing_session()
    try:
        session.add(
            McpToolListSnapshot(
                server_id="srv1",
                read_date="2026-12-22",
                tool_name="detailed_tool",
                title=None,
                description="A tool with recorded metadata.",
                param_names=["argument"],
                annotations={"retry_safe": True, "undo_tool": "undo_tool"},
                tool_sha256="detailed-hash",
                source="mcpsec_test",
                observed_at=observed_at,
            )
        )
        session.add(
            McpToolListSnapshot(
                server_id="srv1",
                read_date="2026-12-28",
                tool_name="names_only_tool",
                title=None,
                description=None,
                param_names=None,
                annotations=None,
                tool_sha256="names-only-hash",
                source="a2ui_test",
                observed_at=observed_at,
            )
        )
        session.add(
            McpHandshakeReading(
                server_id="srv1",
                read_date="2026-12-28",
                init_status=200,
                tools_status=401,
                protocol_version=None,
                server_name="Example MCP server",
                server_version="1.0",
                instructions=None,
                capabilities={"tools": {}},
                www_auth=None,
                tool_count=2,
                tools_sha256="tools-hash",
                source="mcpx_test",
                observed_at=observed_at,
            )
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)

    response = client.get("/api/action-safety/srv1")
    assert response.status_code == 200, response.text
    assert response.json(), response.text

    unknown_response = client.get("/api/action-safety/server-with-no-recordings")
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()
    assert "UNKNOWN" in json.dumps(unknown_body, default=str), unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)