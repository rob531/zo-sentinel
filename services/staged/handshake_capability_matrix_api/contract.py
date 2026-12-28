"""Acceptance self-test for the handshake capability matrix API."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import JSON, create_engine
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    capability_type = McpHandshakeReading.__table__.c.capabilities.type
    capability_payloads = [
        {"tools": True, "resources": True},
        {"tools": True, "prompts": True},
        {"resources": True, "prompts": True},
    ]

    session = TestingSession()
    for index, capabilities in enumerate(capability_payloads, start=1):
        stored_capabilities: object
        if isinstance(capability_type, JSON):
            stored_capabilities = capabilities
        else:
            stored_capabilities = json.dumps(capabilities)
        session.add(
            McpHandshakeReading(
                server_id=f"srv{index}",
                read_date=datetime.now(timezone.utc),
                protocol_version=f"1.{index}.0",
                server_name=f"Server {index}",
                capabilities=stored_capabilities,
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

    response = TestClient(app).get("/api/handshake/capability-matrix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_readings"] == 3, body
    assert body["capability_count"] >= 2, body
    tools = next(
        item for item in body["capabilities"] if item["capability"] == "tools"
    )
    assert tools["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)