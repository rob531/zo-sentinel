"""Acceptance self-test for the data ask sheet API."""
from __future__ import annotations

import json
import sys


def run() -> bool:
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            server_id="contract-server",
            read_date="2026-12-22",
            tool_name="detailed_tool",
            title=None,
            description="A detailed tool description.",
            param_names=["server_id", "query"],
            annotations={"requires": "server identifier"},
            tool_sha256="detailed-tool-sha256",
            source="mcpsec_contract",
        )
    )
    session.add(
        McpToolListSnapshot(
            server_id="contract-server",
            read_date="2026-12-28",
            tool_name="names_only_tool",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="names-only-tool-sha256",
            source="a2ui_contract",
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="contract-server",
            read_date="2026-12-22",
            init_status=200,
            tools_status=200,
            protocol_version="2025-06-18",
            server_name="Contract Server",
            server_version="1.0.0",
            instructions="Use the available tools carefully.",
            capabilities={"tools": True},
            www_auth=None,
            tool_count=2,
            tools_sha256="tools-sha256",
            source="mcpx_contract",
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)

    response = client.get("/api/asks/contract-server")
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict), body

    unknown_response = client.get("/api/asks/unknown-contract-server")
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()
    assert isinstance(unknown_body, dict), unknown_body
    assert "UNKNOWN" in json.dumps(unknown_body), unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)