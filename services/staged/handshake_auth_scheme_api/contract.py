from __future__ import annotations

import sys
from datetime import datetime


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
                read_date="2025-01-01",
                init_status=200,
                protocol_version="2025-03-26",
                tool_count=3,
                tools_status=200,
                www_auth="Bearer token-1",
                observed_at=datetime(2025, 1, 1, 0, 0, 0),
            ),
            McpHandshakeReading(
                server_id="srv-2",
                read_date="2025-01-01",
                init_status=200,
                protocol_version="2025-03-26",
                tool_count=2,
                tools_status=200,
                www_auth="Bearer token-2",
                observed_at=datetime(2025, 1, 1, 0, 1, 0),
            ),
            McpHandshakeReading(
                server_id="srv-3",
                read_date="2025-01-01",
                init_status=200,
                protocol_version="2025-03-26",
                tool_count=1,
                tools_status=200,
                www_auth="Basic credentials",
                observed_at=datetime(2025, 1, 1, 0, 2, 0),
            ),
            McpHandshakeReading(
                server_id="srv-4",
                read_date="2025-01-01",
                init_status=200,
                protocol_version="2025-03-26",
                tool_count=1,
                tools_status=200,
                www_auth=None,
                observed_at=datetime(2025, 1, 1, 0, 3, 0),
            ),
            McpHandshakeReading(
                server_id="srv-5",
                read_date="2025-01-01",
                init_status=500,
                protocol_version="2025-03-26",
                tool_count=0,
                tools_status=500,
                www_auth="Digest realm=example",
                observed_at=datetime(2025, 1, 1, 0, 4, 0),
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

    with TestClient(app) as client:
        response = client.get("/api/handshake/auth-scheme")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total"] == 5, body
    assert body["init_failures"] == 1, body
    assert body["no_auth_challenge"] == 1, body
    assert {"scheme": "Bearer", "count": 2} in body["schemes"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)