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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add(
        McpHandshakeReading(
            server_id="srv-1",
            read_date=now,
            observed_at=now,
            www_auth='Bearer realm="one"',
            init_status="success",
            tools_status="success",
            tool_count=2,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-2",
            read_date=now,
            observed_at=now,
            www_auth='Bearer realm="two"',
            init_status="success",
            tools_status="failed",
            tool_count=0,
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-3",
            read_date=now,
            observed_at=now,
            www_auth=None,
            init_status="failed",
            tools_status="failed",
            tool_count=0,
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
    response = client.get("/api/handshake/www-auth")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 3, body
    assert body["with_www_auth"] == 2, body
    assert body["without_www_auth"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)