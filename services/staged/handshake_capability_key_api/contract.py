"""Acceptance self-test for the handshake capability key API."""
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
    from app.models import McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                capabilities={"tools": {}, "resources": {}},
                init_status=0,
                read_date=date(2025, 1, 1),
                server_id="server-1",
            ),
            McpHandshakeReading(
                capabilities={"tools": {}, "prompts": {}},
                init_status=0,
                read_date=date(2025, 1, 2),
                server_id="server-1",
            ),
            McpHandshakeReading(
                capabilities={"resources": {}, "prompts": {}},
                init_status=0,
                read_date=date(2025, 1, 3),
                server_id="server-2",
            ),
            McpHandshakeReading(
                capabilities={"tools": {}, "resources": {}, "prompts": {}},
                init_status=0,
                read_date=date(2025, 1, 4),
                server_id="server-2",
            ),
        ]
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
        response = client.get("/api/handshake/capabilities")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_readings"] == 4, body
    capability_keys = body["capability_keys"]
    tools = next(item for item in capability_keys if item["capability"] == "tools")
    assert tools["reading_count"] == 3, body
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