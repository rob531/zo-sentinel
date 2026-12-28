"""Acceptance self-test for the unauthenticated-access risk join service."""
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
    from app.models import Base, McpServerRegistry, McpUnauthAccess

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
            McpServerRegistry(
                server_id="unauth-srv-1",
                name="Registry Server One",
                risk_tier="HIGH",
                registry_source="test-registry",
            ),
            McpServerRegistry(
                server_id="unauth-srv-2",
                name="Registry Server Two",
                risk_tier="LOW",
                registry_source="test-registry",
            ),
            McpUnauthAccess(
                server_id="unauth-srv-1",
                url="http://unauth-srv-1.test",
                unauth_access="true",
                source="test-source",
                updated_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            McpUnauthAccess(
                server_id="unauth-srv-2",
                url="http://unauth-srv-2.test",
                unauth_access="false",
                source="test-source",
                updated_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            McpUnauthAccess(
                server_id="unauth-srv-3",
                url="http://unauth-srv-3.test",
                unauth_access="true",
                source="test-source",
                updated_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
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
    response = client.get("/api/registry/unauth-risk")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 3, body
    assert sum(item["count"] for item in body["by_unauth_access"]) == 3, body

    unmatched = next(row for row in body["rows"] if row["server_id"] == "unauth-srv-3")
    assert unmatched["risk_tier"] is None, unmatched
    assert unmatched["name"] is None, unmatched

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)