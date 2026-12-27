"""Contract self-test for registry_event_registry_type_top_api."""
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

    session = TestingSession()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="registry-a",
                registry_type="npm",
                server_id="server-1",
                published_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                version="1.0.0",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="registry-a",
                registry_type="npm",
                server_id="server-2",
                published_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                version="1.0.1",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="registry-b",
                registry_type="npm",
                server_id="server-3",
                published_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                version="1.0.2",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="registry-b",
                registry_type="pypi",
                server_id="server-4",
                published_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                version="2.0.0",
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
    response = client.get("/api/registry/events/registry-type")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["limit"] == 15, body
    assert body["count"] == 2, body
    assert len(body["registry_types"]) == 2, body

    by_type = {item["registry_type"]: item for item in body["registry_types"]}
    assert "npm" in by_type, body
    npm = by_type["npm"]
    assert npm["event_count"] == 3, body
    assert npm["server_count"] == len({"server-1", "server-2", "server-3"}), body
    assert npm["last_published_at"], body
    assert {item["registry_name"] for item in npm["registries"]} == {
        "registry-a",
        "registry-b",
    }, body

    assert "pypi" in by_type, body
    assert by_type["pypi"]["event_count"] == 1, body
    assert by_type["pypi"]["server_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)