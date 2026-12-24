"""Acceptance self-test for the service health status mix endpoint."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now().replace(microsecond=0)
    recent = (now - timedelta(seconds=5)).isoformat(sep=" ")
    stale = (now - timedelta(hours=2)).isoformat(sep=" ")

    s = TestingSession()
    s.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS service_health (
                service TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                last_heartbeat TEXT,
                meta TEXT
            )
            """
        )
    )
    s.execute(
        text(
            """
            INSERT INTO service_health (service, status, last_heartbeat, meta)
            VALUES (:service, :status, :last_heartbeat, :meta)
            """
        ),
        [
            {
                "service": "healthy-a",
                "status": "healthy",
                "last_heartbeat": recent,
                "meta": "{}",
            },
            {
                "service": "healthy-b",
                "status": "healthy",
                "last_heartbeat": recent,
                "meta": "{}",
            },
            {
                "service": "stale-service",
                "status": "healthy",
                "last_heartbeat": stale,
                "meta": "{}",
            },
            {
                "service": "down-service",
                "status": "down",
                "last_heartbeat": recent,
                "meta": "{}",
            },
        ],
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

    with TestClient(app) as client:
        response = client.get("/api/service-health/status-mix")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total"] == 4, body
    assert any(item["service"] == "stale-service" for item in body["stale"]), body
    assert body["status_counts"].get("down") == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)