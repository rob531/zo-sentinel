"""Acceptance self-test for the registry event host topology API.

Run with:
    python -m services.staged.registry_event_host_topology_api.contract
"""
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
    from app.models import McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpRegistryEvent(
                registry_name="registry-one",
                version="1.0.0",
                server_id="server-one",
                published_at=now,
                remote_host="host-a.example",
                remote_path="/server-one",
                registry_type="npm",
                ecosystem="node",
                package="package-one",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-two",
                version="1.0.0",
                server_id="server-two",
                published_at=now,
                remote_host="host-a.example",
                remote_path="/server-two",
                registry_type="npm",
                ecosystem="node",
                package="package-two",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-three",
                version="1.0.0",
                server_id="server-three",
                published_at=now,
                remote_host="host-a.example",
                remote_path="/server-three",
                registry_type="npm",
                ecosystem="node",
                package="package-three",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-four",
                version="1.0.0",
                server_id="server-four",
                published_at=now,
                remote_host=None,
                remote_path="/server-four",
                registry_type="npm",
                ecosystem="node",
                package="package-four",
                source="registry",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-five",
                version="1.0.0",
                server_id="server-five",
                published_at=now,
                remote_host="host-b.example",
                remote_path="/server-five",
                registry_type="pypi",
                ecosystem="python",
                package="package-five",
                source="registry",
                observed_at=now,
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
    response = client.get("/api/registry-events/host-topology?limit=50")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 5, body
    assert body["distinct_hosts"] == 2, body
    assert body["hostless_events"] == 1, body
    assert body["top_hosts"][0]["count"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)