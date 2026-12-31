"""Acceptance self-test for registry_event_remote_host_card_api."""
from __future__ import annotations

import sys


def run() -> bool:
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

    session = TestingSession()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="registry-a",
                version="1.0.0",
                ecosystem="npm",
                package="package-a",
                remote_host="host-a",
                remote_path="/package-a",
                registry_type="npm",
                server_id="server-a",
                source="acceptance",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-a",
                version="1.1.0",
                ecosystem="npm",
                package="package-b",
                remote_host="host-a",
                remote_path="/package-b",
                registry_type="npm",
                server_id="server-b",
                source="acceptance",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-b",
                version="2.0.0",
                ecosystem="pypi",
                package="package-c",
                remote_host="host-b",
                remote_path="/package-c",
                registry_type="pypi",
                server_id="server-a",
                source="acceptance",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-b",
                version="2.1.0",
                ecosystem="pypi",
                package="package-d",
                remote_host="host-b",
                remote_path="/package-d",
                registry_type="pypi",
                server_id="server-b",
                source="acceptance",
            ),
            McpRegistryEvent(
                id=5,
                registry_name="registry-c",
                version="3.0.0",
                ecosystem="npm",
                package="package-e",
                remote_host=None,
                remote_path="/package-e",
                registry_type="npm",
                server_id="server-c",
                source="acceptance",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry-events/remote-host-cardinality")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 5, body
    assert body["distinct_remote_hosts"] == 2, body
    assert body["events_missing_remote_host"] == 1, body

    top_remote_hosts = body["top_remote_hosts"]
    counts = [item["count"] for item in top_remote_hosts]
    assert counts == sorted(counts, reverse=True), body
    assert len(top_remote_hosts) == 2, body
    assert {item["remote_host"] for item in top_remote_hosts} == {"host-a", "host-b"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)