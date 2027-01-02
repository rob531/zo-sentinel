"""Contract acceptance self-test for handshake_observed_age_buckets_api."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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
                id=1,
                server_id="srv-age-1",
                read_date=(now - timedelta(hours=5)).isoformat(),
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                server_name="Server 1",
                server_version="1.0.0",
                tool_count=3,
                tools_sha256="hash-1",
                source="test",
                observed_at=now - timedelta(hours=5),
            ),
            McpHandshakeReading(
                id=2,
                server_id="srv-age-2",
                read_date=(now - timedelta(days=2)).isoformat(),
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                server_name="Server 2",
                server_version="1.0.0",
                tool_count=4,
                tools_sha256="hash-2",
                source="test",
                observed_at=now - timedelta(days=2),
            ),
            McpHandshakeReading(
                id=3,
                server_id="srv-age-3",
                read_date=(now - timedelta(days=15)).isoformat(),
                init_status=500,
                tools_status=200,
                protocol_version="2024-11-05",
                server_name="Server 3",
                server_version="1.0.0",
                tool_count=5,
                tools_sha256="hash-3",
                source="test",
                observed_at=now - timedelta(days=15),
            ),
            McpHandshakeReading(
                id=4,
                server_id="srv-age-4",
                read_date=(now - timedelta(days=120)).isoformat(),
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                server_name="Server 4",
                server_version="1.0.0",
                tool_count=6,
                tools_sha256="hash-4",
                source="test",
                observed_at=now - timedelta(days=120),
            ),
        ]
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

    client = TestClient(app)
    response = client.get("/api/handshakes/observed-age-buckets")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 4, body
    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert buckets["90d+"] == 1, body
    assert body["servers_with_init_failure"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)