"""contract.py -- acceptance self-test for handshake_capabilities_shape_api."""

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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                read_date="2026-01-01",
                server_id="srv1",
                server_name="server-1",
                capabilities={"tools": {}},
                tool_count=0,
            ),
            McpHandshakeReading(
                id=2,
                read_date="2026-01-01",
                server_id="srv2",
                server_name="server-2",
                capabilities={"tools": {}, "resources": {}},
                tool_count=1,
            ),
            McpHandshakeReading(
                id=3,
                read_date="2026-01-01",
                server_id="srv3",
                server_name="server-3",
                capabilities=None,
                tool_count=0,
            ),
            McpHandshakeReading(
                id=4,
                read_date="2026-01-01",
                server_id="srv4",
                server_name="server-4",
                capabilities={},
                tool_count=0,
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

    client = TestClient(app)
    response = client.get("/api/handshake/capabilities-shape")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 4, body
    assert body["with_capabilities"] == 3, body
    assert body["without_capabilities"] == 1, body
    assert body["tools_advertised_no_tool_count"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)