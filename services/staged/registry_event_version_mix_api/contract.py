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
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpRegistryEvent(
                registry_name="registry-a",
                version="1.0.0",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-a",
                version="2.0.0",
                observed_at=now,
            ),
            McpRegistryEvent(
                registry_name="registry-b",
                version="1.0.0",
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
    response = client.get("/api/registry/event-version-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert "generated_at" in body, body
    assert "registries" in body, body

    registries = body["registries"]
    assert len(registries) == 2, body
    assert sum(item["total_events"] for item in registries) == 3, body

    by_name = {item["registry_name"]: item for item in registries}
    assert by_name["registry-a"]["total_events"] == 2, body
    assert by_name["registry-b"]["total_events"] == 1, body

    versions_a = {
        item["version"]: item["count"] for item in by_name["registry-a"]["versions"]
    }
    versions_b = {
        item["version"]: item["count"] for item in by_name["registry-b"]["versions"]
    }
    assert versions_a["1.0.0"] == 1, body
    assert versions_a["2.0.0"] == 1, body
    assert versions_b["1.0.0"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loud
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)