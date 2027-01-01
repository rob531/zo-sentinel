"""Acceptance self-test for the assessment lag histogram service."""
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

    now = datetime.now()
    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="srv-lag-1",
                name="inside-24h-1",
                first_seen=now - timedelta(minutes=30),
                last_assessed=now,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-lag-2",
                name="inside-24h-2",
                first_seen=now - timedelta(hours=2),
                last_assessed=now,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-lag-3",
                name="beyond-24h",
                first_seen=now - timedelta(days=2),
                last_assessed=now,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-lag-4",
                name="never-assessed-1",
                first_seen=now - timedelta(days=10),
                last_assessed=None,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-lag-5",
                name="inside-24h-3",
                first_seen=now - timedelta(hours=6),
                last_assessed=now,
                risk_tier="LOW",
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

    with TestClient(app) as client:
        response = client.get("/api/freshness/assessment-lag")
        assert response.status_code == 200, response.text
        body = response.json()

    buckets = body["buckets"]
    assert sum(item["count"] for item in buckets) == body["total"], body
    assert body["total"] == 5, body
    assert body["never_assessed"] >= 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)