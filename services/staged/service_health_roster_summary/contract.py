"""Acceptance self-test for the service_health_roster_summary service."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import JSON, Column, DateTime, MetaData, String, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry  # noqa: F401

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    health_metadata = MetaData()
    service_health = Table(
        "service_health",
        health_metadata,
        Column("service", String, primary_key=True),
        Column("last_heartbeat", DateTime, nullable=False),
        Column("status", String, nullable=False),
        Column("meta", JSON),
    )
    health_metadata.create_all(engine)

    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    session = TestingSession()
    session.execute(
        service_health.insert(),
        [
            {
                "service": "fresh-service",
                "last_heartbeat": now - timedelta(seconds=10),
                "status": "healthy",
                "meta": {"region": "local"},
            },
            {
                "service": "aging-service",
                "last_heartbeat": now - timedelta(minutes=30),
                "status": "degraded",
                "meta": {"region": "remote"},
            },
            {
                "service": "stale-service",
                "last_heartbeat": now - timedelta(hours=2),
                "status": "stale",
                "meta": {"region": "remote"},
            },
        ],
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
    response = client.get("/api/health/roster")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    buckets = body["buckets"]
    assert buckets["fresh"] == 1, body
    assert buckets["aging"] == 1, body
    assert buckets["stale"] == 1, body
    assert sum(buckets.values()) == 3, body

    entries = body["services"]
    assert len(entries) == 3, body
    for entry in entries:
        assert set(("service", "status", "age_seconds", "bucket")) <= set(entry), entry
        assert isinstance(entry["age_seconds"], (int, float)), entry
        assert entry["bucket"] in {"fresh", "aging", "stale"}, entry

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)