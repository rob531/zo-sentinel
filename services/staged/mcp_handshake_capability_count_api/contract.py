"""Acceptance self-test for the staged MCP handshake capability-count API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        McpHandshakeReading(
            server_id="srv-zero",
            protocol_version="2024-11-05",
            server_name="Zero Capability Server",
            server_version="1.0.0",
            capabilities="{}",
            tool_count=0,
            read_date="2024-01-01",
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-two",
            protocol_version="2024-11-05",
            server_name="Two Capability Server",
            server_version="1.0.0",
            capabilities='{"tools": {}, "resources": {}}',
            tool_count=2,
            read_date="2024-01-01",
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-three",
            protocol_version="2024-11-05",
            server_name="Three Capability Server",
            server_version="1.0.0",
            capabilities='{"tools": {}, "resources": {}, "prompts": {}}',
            tool_count=3,
            read_date="2024-01-01",
        )
    )
    session.commit()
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
    response = client.get("/api/handshake/capability-counts")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_readings"] == 3, body
    assert any(
        band["count"] == 0 and band["readings"] == 1
        for band in body["capability_count_bands"]
    ), body
    assert any(
        item["key"] == "tools" for item in body["top_capability_keys"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)