"""Acceptance self-test for the handshake WWW-Authenticate presence rate API."""
from __future__ import annotations

import sys
from datetime import date, timedelta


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

    today = date.today()
    read_date = today - timedelta(days=1)
    session = TestingSession()
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                server_id="srv-1",
                read_date=read_date,
                www_auth="Bearer realm=\"mcp\"",
                source="registry-a",
            ),
            McpHandshakeReading(
                id=2,
                server_id="srv-2",
                read_date=read_date,
                www_auth="Basic realm=\"mcp\"",
                source="registry-a",
            ),
            McpHandshakeReading(
                id=3,
                server_id="srv-3",
                read_date=read_date,
                www_auth=None,
                source="registry-b",
            ),
            McpHandshakeReading(
                id=4,
                server_id="srv-4",
                read_date=read_date,
                www_auth=None,
                source="registry-b",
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
    response = client.get("/api/handshake/www-auth-present-rate")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_readings"] == 4, body
    assert body["with_www_auth"] == 2, body
    assert body["without_www_auth"] == 2, body
    assert body["present_rate"] == 0.5, body
    assert len(body["by_source"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)