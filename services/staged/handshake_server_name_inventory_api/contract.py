"""Acceptance self-test for the handshake server-name inventory API."""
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
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="srv-1",
                    server_name="Known Product",
                    server_version="1.0.0",
                    tool_count=3,
                    observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                    read_date="2024-01-01",
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="srv-1",
                    server_name="Known Product",
                    server_version="1.0.0",
                    tool_count=4,
                    observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                    read_date="2024-01-02",
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="srv-2",
                    server_name="",
                    server_version="",
                    tool_count=0,
                    observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                    read_date="2024-01-03",
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/handshake/server-names")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_rows"] == 3, body
    assert body["distinct_names"] == 2, body

    items = body["items"]
    known = next(item for item in items if item["server_name"] == "Known Product")
    assert known["readings"] >= 2, body
    assert known["servers"] >= 1, body
    assert known["last_seen"], body
    parsed_last_seen = datetime.fromisoformat(
        known["last_seen"].replace("Z", "+00:00")
    )
    assert parsed_last_seen is not None, body

    assert any(
        item["server_name"] in ("", None) and item["readings"] == 1
        for item in items
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)