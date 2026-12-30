"""Acceptance self-test for registry_event_host_distribution_api."""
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
    from app.models import Base, McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="registry-one",
                version="1.0.0",
                server_id="server-one",
                observed_at=now - timedelta(days=1),
                remote_host="github.com",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-two",
                version="1.0.0",
                server_id="server-two",
                observed_at=now - timedelta(days=2),
                remote_host="github.com",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-three",
                version="1.0.0",
                server_id="server-three",
                observed_at=now - timedelta(days=3),
                remote_host="example.org",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-four",
                version="1.0.0",
                server_id="server-four",
                observed_at=now - timedelta(days=4),
                remote_host="",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry-events/top-hosts")
    assert response.status_code == 200, response.text

    body = response.json()
    hosts = body["hosts"]
    assert hosts[0]["remote_host"] == "github.com", body
    assert hosts[0]["events"] == 2, body
    assert any(host["remote_host"] == "unknown" for host in hosts), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)