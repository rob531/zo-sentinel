"""Acceptance self-test for registry_remote_host_concentration_api."""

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
                registry_name="registry-one",
                version="1.0.0",
                server_id="server-1",
                published_at=now,
                remote_host="alpha.example",
                remote_path="/packages/one",
                registry_type="npm",
                ecosystem="npm",
                package="one",
                source="test",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-one",
                version="1.0.1",
                server_id="server-1",
                published_at=now,
                remote_host="alpha.example",
                remote_path="/packages/two",
                registry_type="npm",
                ecosystem="npm",
                package="two",
                source="test",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-two",
                version="2.0.0",
                server_id="server-2",
                published_at=now,
                remote_host="alpha.example",
                remote_path="/packages/three",
                registry_type="pypi",
                ecosystem="pypi",
                package="three",
                source="test",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-three",
                version="3.0.0",
                server_id="server-3",
                published_at=now,
                remote_host="beta.example",
                remote_path="/packages/four",
                registry_type="npm",
                ecosystem="npm",
                package="four",
                source="test",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=5,
                registry_name="registry-three",
                version="3.0.1",
                server_id="server-3",
                published_at=now,
                remote_host=None,
                remote_path="/packages/five",
                registry_type="npm",
                ecosystem="npm",
                package="five",
                source="test",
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
    response = client.get("/api/registry/remote-host-concentration")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5, body
    assert body["top"], body
    assert body["top"][0]["remote_host"] == "alpha.example", body
    assert body["top"][0]["events"] == 3, body
    assert any(entry["remote_host"] == "UNKNOWN" for entry in body["top"]), body

    limited = client.get("/api/registry/remote-host-concentration?limit=1")
    assert limited.status_code == 200, limited.text
    limited_body = limited.json()
    assert len(limited_body["top"]) == 1, limited_body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)