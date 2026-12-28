"""Acceptance self-test for the handshake instructions length profile service."""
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
    session.add(
        McpHandshakeReading(
            server_id="srv-empty",
            instructions="",
            tool_count=0,
            read_date=date(2024, 1, 1),
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-short",
            instructions="short instructions",
            tool_count=1,
            read_date=date(2024, 1, 1),
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-long",
            instructions="x" * 1200,
            tool_count=2,
            read_date=date(2024, 1, 1),
        )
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
    response = client.get("/api/profile/handshake/instructions-length")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert body["null_count"] == 1, body
    assert body["max_length"] == 1200, body

    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets["empty"] == 1, body
    assert buckets["1-200"] == 1, body
    assert buckets["1001-5000"] == 1, body
    assert buckets["201-1000"] == 0, body
    assert buckets[">5000"] == 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)