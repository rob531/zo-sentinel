"""Acceptance self-test for the handshake protocol-version API."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                server_id="server-1",
                read_date=now,
                observed_at=now,
                init_status=0,
                tool_count=10,
                protocol_version="v1",
            ),
            McpHandshakeReading(
                server_id="server-2",
                read_date=now,
                observed_at=now,
                init_status=1,
                tool_count=20,
                protocol_version="v1",
            ),
            McpHandshakeReading(
                server_id="server-3",
                read_date=now,
                observed_at=now,
                init_status=0,
                tool_count=30,
                protocol_version="v1",
            ),
            McpHandshakeReading(
                server_id="server-4",
                read_date=now,
                observed_at=now,
                init_status=0,
                tool_count=40,
                protocol_version="v2",
            ),
            McpHandshakeReading(
                server_id="server-5",
                read_date=now,
                observed_at=now,
                init_status=1,
                tool_count=50,
                protocol_version="v2",
            ),
            McpHandshakeReading(
                server_id="server-6",
                read_date=now,
                observed_at=now,
                init_status=0,
                tool_count=60,
                protocol_version=None,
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
    response = client.get("/api/handshake/protocol-versions")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 6, body

    versions = body["versions"]
    assert any(version["count"] == 3 for version in versions), body
    unknown = next(
        version for version in versions if version["protocol_version"] == "unknown"
    )
    assert unknown["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)