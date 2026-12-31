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

    observed_at = datetime.now(timezone.utc)
    session = TestingSession()
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-1",
            capabilities={"tools": {}},
            protocol_version="2025-03-26",
            observed_at=observed_at,
            read_date=observed_at,
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            server_id="srv-2",
            capabilities={"tools": {"nested_key": {"enabled": True}}},
            protocol_version="2025-03-26",
            observed_at=observed_at,
            read_date=observed_at,
        )
    )
    session.add(
        McpHandshakeReading(
            id=3,
            server_id="srv-3",
            capabilities=None,
            protocol_version="2025-03-26",
            observed_at=observed_at,
            read_date=observed_at,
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
    response = client.get("/api/handshake/capabilities/mix?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["capability_keys"], body
    assert body["unreadable_capabilities"] == 1, body
    assert len(body["protocol_versions"]) == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)