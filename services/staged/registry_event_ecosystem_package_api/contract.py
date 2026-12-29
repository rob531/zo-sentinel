"""Acceptance self-test for the registry event ecosystem package API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    observed_at = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                ecosystem="npm",
                package="pkg-a",
                server_id="srv-a",
                version="1.0.0",
                observed_at=observed_at,
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                ecosystem="npm",
                package="pkg-a",
                server_id="srv-a",
                version="1.0.1",
                observed_at=observed_at - timedelta(minutes=1),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="pypi",
                ecosystem="pypi",
                package=None,
                server_id="srv-b",
                version="2.0.0",
                observed_at=observed_at - timedelta(minutes=2),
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
    response = client.get("/api/registry/event-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_events"] == 3, body
    assert body["unknown_package_events"] == 1, body

    npm_count = next(
        item["events"]
        for item in body["ecosystems"]
        if item["ecosystem"] == "npm"
    )
    assert npm_count == 2, body
    assert body["top_packages"][0]["package"] == "pkg-a", body
    assert body["top_packages"][0]["servers"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)