"""Acceptance self-test for registry_event_remote_host_concentration_api."""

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
    from app.models import Base, McpRegistryEvent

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
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                version="1.0.0",
                server_id="srv-1",
                published_at=now,
                remote_host="github.com",
                remote_path="/org/repo",
                registry_type="npm",
                ecosystem="npm",
                package="pkg-a",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                version="2.0.0",
                server_id="srv-2",
                published_at=now,
                remote_host="github.com",
                remote_path="/org/other",
                registry_type="npm",
                ecosystem="npm",
                package="pkg-b",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=3,
                registry_name="pypi",
                version="3.0.0",
                server_id="srv-1",
                published_at=now,
                remote_host="github.com",
                remote_path="/org/third",
                registry_type="pypi",
                ecosystem="pypi",
                package="pkg-c",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=4,
                registry_name="npm",
                version="4.0.0",
                server_id="srv-3",
                published_at=now,
                remote_host="gitlab.com",
                remote_path="/org/repo",
                registry_type="npm",
                ecosystem="npm",
                package="pkg-d",
                source="registry",
                observed_at=now,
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
    response = client.get("/api/registry-events/remote-host-concentration")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 4, body
    assert body["hosts"][0]["remote_host"] == "github.com", body
    assert body["hosts"][0]["events"] == 3, body
    assert body["hosts"][0]["servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)