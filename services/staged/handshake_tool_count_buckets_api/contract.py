"""Acceptance self-test for the handshake tool-count buckets API."""
from __future__ import annotations

import sys
from datetime import date, datetime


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
        today = date.today()
        observed_at = datetime.utcnow()
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="contract-server-1",
                    read_date=today,
                    observed_at=observed_at,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=0,
                    source="contract",
                ),
                McpHandshakeReading(
                    server_id="contract-server-2",
                    read_date=today,
                    observed_at=observed_at,
                    init_status=500,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=3,
                    source="contract",
                ),
                McpHandshakeReading(
                    server_id="contract-server-3",
                    read_date=today,
                    observed_at=observed_at,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=12,
                    source="contract",
                ),
                McpHandshakeReading(
                    server_id="contract-server-4",
                    read_date=today,
                    observed_at=observed_at,
                    init_status=200,
                    tools_status=200,
                    protocol_version="2024-11-05",
                    tool_count=40,
                    source="contract",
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
    response = client.get("/api/handshake/tool-count-buckets?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    large = next(item for item in body["buckets"] if item["bucket"] == "large")
    assert large["count"] == 1, body
    assert body["failure_total"] == 1, body
    assert body["total_readings"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)