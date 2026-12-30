"""Acceptance self-test for the handshake capability surface API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    session.add(
        McpHandshakeReading(
            server_id="srv-capabilities",
            read_date=datetime.now(timezone.utc),
            capabilities={"tools": {}, "resources": {}},
            tool_count=3,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-empty",
            read_date=datetime.now(timezone.utc),
            capabilities={},
            tool_count=0,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-null",
            read_date=datetime.now(timezone.utc),
            capabilities=None,
            tool_count=0,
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
    response = client.get("/api/handshake/capability-surface")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 3, body
    assert body["servers_without_capabilities"] >= 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)