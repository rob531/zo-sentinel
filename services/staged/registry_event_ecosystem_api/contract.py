"""Acceptance self-test for the registry event ecosystem API."""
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
                ecosystem="npm",
                registry_name="npm-primary",
                server_id="srv-1",
                published_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
                observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
                package="example-one",
                version="1.0.0",
                registry_type="npm",
                source="test",
            ),
            McpRegistryEvent(
                id=2,
                ecosystem="npm",
                registry_name="npm-mirror",
                server_id="srv-2",
                published_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
                observed_at=datetime(2024, 1, 4, tzinfo=timezone.utc),
                package="example-two",
                version="2.0.0",
                registry_type="npm",
                source="test",
            ),
            McpRegistryEvent(
                id=3,
                ecosystem="pypi",
                registry_name="pypi-primary",
                server_id="srv-3",
                published_at=datetime(2024, 1, 5, tzinfo=timezone.utc),
                observed_at=datetime(2024, 1, 6, tzinfo=timezone.utc),
                package="example-three",
                version="3.0.0",
                registry_type="pypi",
                source="test",
            ),
            McpRegistryEvent(
                id=4,
                ecosystem="pypi",
                registry_name="pypi-mirror",
                server_id="srv-3",
                published_at=datetime(2024, 1, 7, tzinfo=timezone.utc),
                observed_at=datetime(2024, 1, 8, tzinfo=timezone.utc),
                package="example-four",
                version="4.0.0",
                registry_type="pypi",
                source="test",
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
    response = client.get("/api/registry-events/ecosystem")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["ecosystems"]) == 2, body
    npm = next(bucket for bucket in body["ecosystems"] if bucket["ecosystem"] == "npm")
    assert npm["events"] == 2, body
    assert npm["servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)