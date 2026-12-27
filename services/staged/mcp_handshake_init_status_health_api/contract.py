"""Acceptance self-test for the MCP handshake health API."""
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
    from app.models import Base, McpHandshakeReading, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add_all(
            [
                McpServerRegistry(server_id="srv1", name="Server One", risk_tier="HIGH"),
                McpServerRegistry(server_id="srv2", name="Server Two", risk_tier="HIGH"),
                McpServerRegistry(server_id="srv3", name="Server Three", risk_tier="LOW"),
            ]
        )
        session.flush()

        reading_date = date.today()
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="srv1",
                    read_date=reading_date,
                    init_status=0,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    server_name="Server One",
                    server_version="1.0.0",
                    tool_count=3,
                    capabilities="tools",
                    source="test",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="srv2",
                    read_date=reading_date,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    server_name="Server Two",
                    server_version="1.0.0",
                    tool_count=5,
                    capabilities="tools,resources",
                    source="test",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="srv3",
                    read_date=reading_date,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2025-03-26",
                    server_name="Server Three",
                    server_version="2.0.0",
                    tool_count=7,
                    capabilities="tools,prompts",
                    source="test",
                ),
            ]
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

    client = TestClient(app)
    response = client.get("/api/handshake/health?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 3, body
    assert body["init_failed"] == 1, body
    assert body["init_ok"] == 2, body
    assert body["tools_ok"] == 3, body
    assert body["tools_failed"] == 0, body
    assert body["init_failure_rate"] == 1 / 3, body
    assert {item["protocol_version"] for item in body["by_protocol"]} == {
        "2024-11-05",
        "2025-03-26",
    }, body
    assert sum(item["count"] for item in body["by_protocol"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)