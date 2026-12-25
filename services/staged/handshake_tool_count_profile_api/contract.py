"""Acceptance self-test for the handshake tool-count profile API."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False)

    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                read_date=date(2025, 1, 1),
                server_id="srv-1",
                tool_count=0,
                protocol_version="v1",
                init_status="ready",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 2),
                server_id="srv-1",
                tool_count=7,
                protocol_version="v1",
                init_status="ready",
            ),
            McpHandshakeReading(
                read_date=date(2025, 1, 3),
                server_id="srv-2",
                tool_count=120,
                protocol_version="v2",
                init_status="ready",
            ),
        ]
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
    response = client.get("/api/handshake/tool-count-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_observations"] == 3, body
    assert body["distinct_servers"] == 2, body
    assert sum(bucket["count"] for bucket in body["buckets"]) == 3, body
    buckets = {bucket["label"]: bucket["count"] for bucket in body["buckets"]}
    assert buckets["100+"] == 1, body
    assert abs(body["mean_tool_count"] - (127 / 3)) < 1e-9, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)