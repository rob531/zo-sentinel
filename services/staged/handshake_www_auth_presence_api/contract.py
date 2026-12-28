"""Acceptance self-test for the handshake WWW-Auth presence API."""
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
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=now,
                    server_id="srv-1",
                    www_auth='Bearer realm="example"',
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=now,
                    server_id="srv-2",
                    www_auth="Basic realm=example",
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=now,
                    server_id="srv-3",
                    www_auth="",
                ),
                McpHandshakeReading(
                    id=4,
                    read_date=now,
                    server_id="srv-4",
                    www_auth=None,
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

    with TestClient(app) as client:
        response = client.get("/api/handshake/www-auth-presence", params={"limit": 10})
        assert response.status_code == 200, response.text
        body = response.json()

        assert body["total"] == 4, body
        assert body["present"] == 2, body
        assert body["absent"] == 2, body
        assert 0 <= body["absent_ratio"] <= 1, body
        assert isinstance(body["sample_values"], list), body
        assert len(body["sample_values"]) <= 10, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)