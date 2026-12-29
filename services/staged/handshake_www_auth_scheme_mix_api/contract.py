"""Acceptance self-test for the staged handshake WWW-Auth scheme mix service."""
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
    session.add_all(
        [
            McpHandshakeReading(
                server_id="srv-1",
                read_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
                www_auth="Bearer abc",
                init_status="ok",
                tools_status="ok",
            ),
            McpHandshakeReading(
                server_id="srv-2",
                read_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
                www_auth="bearer def",
                init_status="ok",
                tools_status="ok",
            ),
            McpHandshakeReading(
                server_id="srv-3",
                read_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
                www_auth="Basic xyz",
                init_status="ok",
                tools_status="ok",
            ),
            McpHandshakeReading(
                server_id="srv-4",
                read_date=datetime(2024, 1, 1, tzinfo=timezone.utc),
                www_auth=None,
                init_status="ok",
                tools_status="ok",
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
    response = client.get("/api/handshake/www-auth-scheme-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    schemes = {item["scheme"]: item for item in body["schemes"]}
    assert schemes["bearer"]["count"] == 2, body
    assert schemes["none"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)