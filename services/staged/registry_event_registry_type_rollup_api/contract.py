"""Acceptance self-test for the registry event type rollup API."""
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
    from app.models import McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="official-registry",
                server_id="official-server-1",
                registry_type="official",
                ecosystem="pypi",
                version="1.0.0",
                observed_at=now,
            ),
            McpRegistryEvent(
                id=2,
                registry_name="official-registry",
                server_id="official-server-1",
                registry_type="official",
                ecosystem="pypi",
                version="1.1.0",
                observed_at=now - timedelta(hours=1),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="official-registry",
                server_id="official-server-2",
                registry_type="official",
                ecosystem="npm",
                version="2.0.0",
                observed_at=now - timedelta(hours=2),
            ),
            McpRegistryEvent(
                id=4,
                registry_name="community-registry",
                server_id="community-server-1",
                registry_type="community",
                ecosystem="npm",
                version="0.1.0",
                observed_at=now - timedelta(hours=3),
            ),
            McpRegistryEvent(
                id=5,
                registry_name="community-registry",
                server_id="community-server-1",
                registry_type="community",
                ecosystem="npm",
                version="0.2.0",
                observed_at=now - timedelta(hours=4),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/registry-events/type-rollup")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 5, body
    assert body["by_ecosystem"], body

    official = next(
        item
        for item in body["by_registry_type"]
        if item["registry_type"] == "official"
    )
    assert official["count"] == 3, body
    assert official["distinct_servers"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)