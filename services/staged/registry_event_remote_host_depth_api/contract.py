"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.registry_event_remote_host_depth_api.contract
"""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpRegistryEvent(
            registry_name="registry-a",
            version="1.0.0",
            server_id="srv-a",
            published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            remote_host="host-a",
            remote_path="/packages/one",
            registry_type="npm",
            ecosystem="node",
            package="one",
            source="test",
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="registry-a",
            version="1.1.0",
            server_id="srv-a",
            published_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            remote_host="host-a",
            remote_path="/packages/two",
            registry_type="pypi",
            ecosystem="python",
            package="two",
            source="test",
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="registry-b",
            version="2.0.0",
            server_id="srv-b",
            published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            remote_host="host-b",
            remote_path="/packages/three",
            registry_type="npm",
            ecosystem="node",
            package="three",
            source="test",
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="registry-c",
            version="3.0.0",
            server_id="srv-c",
            published_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
            remote_host=None,
            remote_path="/packages/four",
            registry_type="npm",
            ecosystem="node",
            package="four",
            source="test",
        )
    )
    s.commit()
    s.close()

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
    response = client.get("/api/registry/events/remote-host-depth")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_hosts"] == 3, body

    hosts = {host["remote_host"]: host for host in body["hosts"]}
    assert "unknown" in hosts, body
    assert hosts["host-a"]["path_count"] == 2, body
    assert hosts["host-b"]["path_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)