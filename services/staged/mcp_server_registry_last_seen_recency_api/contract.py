"""Acceptance self-test for the MCP registry last-seen recency API."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="contract-lt-1d",
            name="Less than one day",
            registry_source="contract",
            last_seen=now - timedelta(hours=2),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="contract-d1-7",
            name="One to seven days",
            registry_source="contract",
            last_seen=now - timedelta(days=3),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="contract-d7-30",
            name="Seven to thirty days",
            registry_source="contract",
            last_seen=now - timedelta(days=20),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="contract-gt-30d",
            name="More than thirty days",
            registry_source="contract",
            last_seen=now - timedelta(days=90),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="contract-never",
            name="Never seen",
            registry_source="contract",
            last_seen=None,
        )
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
    response = client.get("/api/registry/last-seen-recency?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    counts = {item["bucket"]: item["count"] for item in body["buckets"]}
    assert counts["lt_1d"] == 1, body
    assert counts["d1_7"] == 1, body
    assert counts["d7_30"] == 1, body
    assert counts["gt_30d"] == 1, body
    assert counts["never"] == 1, body
    assert sum(item["count"] for item in body["buckets"]) == body["total"] == 5, body
    assert body["window_days"] == 30, body
    assert any(item["registry_source"] == "contract" and item["count"] == 5 for item in body["by_source"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)