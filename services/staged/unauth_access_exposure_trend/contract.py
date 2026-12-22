"""Acceptance self-test for the unauthenticated access exposure trend service."""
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
    from app.models import Base, McpUnauthAccess

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    session = TestingSession()
    session.add(
        McpUnauthAccess(
            server_id="srv-open",
            source="test",
            unauth_access="yes",
            updated_at=now - timedelta(days=1),
            url="http://open.example",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv-closed",
            source="test",
            unauth_access="no",
            updated_at=now - timedelta(days=1),
            url="http://closed.example",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv-unknown",
            source="test",
            unauth_access="pending",
            updated_at=now - timedelta(days=2),
            url="http://unknown.example",
        )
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
    response = client.get("/api/unauth/exposure-trend", params={"days": 30})
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["series"]) >= 2, body
    assert sum(day["open"] for day in body["series"]) == 1, body
    assert body["totals"]["open"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)