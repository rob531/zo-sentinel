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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-1",
            read_date=date(2025, 1, 1),
            init_status=200,
            tools_status=200,
            protocol_version=None,
            server_name="Server One",
            capabilities={},
            tool_count=2,
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            server_id="srv-2",
            read_date=date(2025, 1, 2),
            init_status=500,
            tools_status=200,
            protocol_version=None,
            server_name="Server Two",
            capabilities={},
            tool_count=3,
            www_auth='Bearer realm="mcp"',
        )
    )
    session.add(
        McpHandshakeReading(
            id=3,
            server_id="srv-3",
            read_date=date(2025, 1, 3),
            init_status=200,
            tools_status=200,
            protocol_version="2025-03-26",
            server_name="Server Three",
            capabilities={},
            tool_count=4,
        )
    )
    session.commit()
    session.close()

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
    response = client.get("/api/handshakes/auth-posture")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 3, body
    assert body["init_failures"] == 1, body
    assert body["www_auth_present"] == 1, body
    assert len(body["protocol_versions"]) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)