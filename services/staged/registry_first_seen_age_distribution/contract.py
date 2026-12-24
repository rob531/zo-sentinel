"""Acceptance self-test for the registry first-seen age distribution service."""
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
    from app.models import Base, McpServerRegistry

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
    session.add(
        McpServerRegistry(
            server_id="age-srv-1",
            name="Current server",
            first_seen=now,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="age-srv-2",
            name="Ten-day server",
            first_seen=now - timedelta(days=10),
        )
    )
    session.add(
        McpServerRegistry(
            server_id="age-srv-3",
            name="Old server",
            first_seen=now - timedelta(days=400),
        )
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
    response = client.get("/api/registry/first-seen-age-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 3, body
    buckets = {item["bucket"]: item["count"] for item in body["buckets"]}
    expected_buckets = {
        "0-1d",
        "1-7d",
        "7-30d",
        "30-90d",
        "90-365d",
        "365d+",
        "unknown",
    }
    assert expected_buckets.issubset(buckets), body
    assert buckets["0-1d"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)