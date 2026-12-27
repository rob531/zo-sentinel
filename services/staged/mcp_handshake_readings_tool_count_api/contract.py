"""Acceptance self-test for the MCP handshake tool-count distribution service."""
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

    session = TestingSession()
    try:
        for tool_count in (0, 0, 3, 40, 120):
            session.add(
                McpHandshakeReading(
                    server_id=f"srv-{tool_count}",
                    read_date=datetime.now(timezone.utc),
                    tool_count=tool_count,
                )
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
    response = client.get("/api/handshake/tool-count-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    buckets = body["buckets"]
    assert sum(bucket["count"] for bucket in buckets) == 5, body
    assert body["zero_tool_share"] == 0.4, body
    assert body["max"] == 120, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)